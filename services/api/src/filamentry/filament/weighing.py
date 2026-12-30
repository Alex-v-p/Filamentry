"""Preview and save a reading independently of any print result or use."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter, Actor
from filamentry.core.errors import ConflictError, InvalidInputError, Issue
from filamentry.core.idempotency import fingerprint
from filamentry.core.plan_schemas import SpoolPlanOut
from filamentry.core.quantities import format_decimal
from filamentry.core.quick_contracts import UndoRef, warning_issue
from filamentry.filament.holds import holds_out
from filamentry.filament.questions import Weighed, open_question
from filamentry.filament.reading import demo_age_clock, place_in_history, plan_of_spool
from filamentry.filament.schemas_amounts import SpoolRefOut
from filamentry.filament.schemas_weighing import (
    MeasuredOut,
    PrintInQuestion,
    SavedWithPrint,
    WeighPreview,
    WeighQuestion,
    WeighRequest,
    WeighResult,
)
from filamentry.filament.trial import leaving_nothing
from filamentry.filament.weigh_answers import answer_that_counts, confirmed_already
from filamentry.printer import from_weighing
from filamentry.printer import service as printer
from filamentry.printer.contracts import WeighedPrint
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, ReadingResult, SpoolDetails, WeighedWhen
from filamentry.spools.free_filament_types import FreeFilament, HeldAs, Hold, HoldPhase
from filamentry.spools.history_contracts import NotCountedReason
from filamentry.spools.print_contracts import Measured, NotMeasured
from filamentry.spools.schemas import AmountOut

# The entry of a weighing, a rough amount and a corrected number.
_ENTRIES = ("spool.weighed", "spool.amount_estimated", "ledger.adjusted")


def preview_weighing(session: Session, spool_id: UUID, request: WeighRequest) -> WeighPreview:
    """What saving would do now. Stores nothing."""
    _check(request)

    return _Weighing(session, spool_id, request).preview()


def save_weighing(
    session: Session, actor: Actor, spool_id: UUID, request: WeighRequest, request_key: str
) -> WeighResult:
    """Timing and outstanding prints are optional. A gain needs specific consent."""
    _check(request)
    named = [] if request.seen_attempt_id is None else [request.seen_attempt_id]
    printer.report_open_prints(session, also_hold=named, planned_run_ids=_planned_runs(session))
    weighing = _Weighing(session, spool_id, request)
    preview = weighing.preview()

    if preview.question is WeighQuestion.BELOW_EMPTY and (
        request.legacy or not request.retain_uncounted
    ):
        message = "This is below the empty weight. Keep the reading without counting it."
        raise InvalidInputError(
            message,
            code="below_empty_weight",
            issues=[Issue(code="below_empty_weight", field="gross_g", message=message)],
        )

    if preview.not_counted and not request.retain_uncounted:
        if preview.not_counted is NotCountedReason.EMPTY_WEIGHT_UNKNOWN:
            field, message = "tare_g", "Enter the empty weight to count this reading."
        elif preview.not_counted is NotCountedReason.ORDER_UNKNOWN and preview.after is None:
            field = "gross_g" if request.gross_g is not None else "stated_net_g"
            message = "The timing is uncertain. Weigh again or keep this reading uncounted."
        else:
            field, message = "when", "Choose when you weighed it to count this reading."
        raise InvalidInputError(
            message,
            code="reading_not_counted",
            issues=[Issue(code="reading_not_counted", field=field, message=message)],
        )

    if request.legacy and preview.question not in (None, WeighQuestion.SHORT):
        raise ConflictError(
            "Check the new question before saving.",
            code="question_changed",
            context={"preview": preview.model_dump(mode="json")},
        )

    if preview.question is WeighQuestion.HEAVIER:
        weighing.check_gain(preview)

    return weighing.save(actor, request_key)


def _planned_runs(session: Session) -> list[UUID]:
    return [
        one.planned_run_id
        for one in printer.unsettled_prints(session)
        if one.planned_run_id is not None
    ]


def _check(request: WeighRequest) -> None:
    if request.gross_g is None and request.stated_net_g is None:
        message = "Enter the weight on the scale."
        raise InvalidInputError(
            message,
            code="weight_needed",
            issues=[Issue(code="weight_needed", field="gross_g", message=message)],
        )

    if request.gross_g is not None and request.stated_net_g is not None:
        message = "Enter either the scale reading or the amount left."
        raise InvalidInputError(
            message, issues=[Issue(code="two_weights", field="gross_g", message=message)]
        )

    if request.for_attempt_id is not None and request.use_for_print:
        raise InvalidInputError(
            "Save the grams of this print in its own form.", code="print_has_a_form"
        )

    if request.gross_g is None and request.use_for_print:
        raise InvalidInputError(
            "Only a weight on the scale says what a print used.", code="weight_needed"
        )


@dataclass(frozen=True)
class _Saved:
    """The outcome of really saving it, inside a trial or for good."""

    reading: ReadingResult
    with_print: WeighedPrint | None
    after: FreeFilament
    measures: MeasuredOut | None
    plan: SpoolPlanOut | None


class _Weighing:
    """One weighing of one spool, as it stands now."""

    def __init__(self, session: Session, spool_id: UUID, request: WeighRequest) -> None:
        self._session = session
        self._spool_id = spool_id
        self._request = request
        self._demo_now = demo_age_clock(session, printer.reported_slots(session))
        self._details: SpoolDetails = spools.get_spool(session, spool_id, demo_now=self._demo_now)
        self._before = self._free()
        self._running = self._prints(
            [
                hold
                for hold in self._holds_without_answers()
                if hold.phase is HoldPhase.RUNNING
                and (not request.legacy or hold.print_id != request.for_attempt_id)
            ],
            is_running=True,
        )
        self._waiting = self._prints(
            [
                hold
                for hold in self._before.holds
                if hold.phase is HoldPhase.ENDED
                and hold.counts
                and hold.is_certain
                and hold.print_id != request.for_attempt_id
            ],
            is_running=False,
        )
        self._said = answer_that_counts(session, request, self._running)

    # --- Preview ---

    def preview(self) -> WeighPreview:
        below_by_g = self._below_empty_by()

        if below_by_g is not None:
            return self._answer(WeighQuestion.BELOW_EMPTY, None, None, below_by_g)

        # No print remains to place the reading against. There is no new balance to
        # preview and no timing question the owner could answer about another print.
        if self._said.when is WeighedWhen.NOT_SURE and self._said.attempt_id is None:
            raw = self._answer(None, None, None, None)
            raw.not_counted = NotCountedReason.ORDER_UNKNOWN
            return raw

        plain, measured_id = self._saved_alone, self._measured_id
        weighed = Weighed(
            self._before,
            plain.after,
            self._running,
            self._waiting,
            measured_id,
            self._said.settled_id,
        )
        question = open_question(weighed, self._request)

        # Older drawers show the balance with the proposed usage unless the owner says No.
        if self._request.legacy and measured_id and self._request.use_for_print is not False:
            with leaving_nothing(self._session):
                plain = self._store(OWNER, measured_id, "preview")

        return self._answer(question, plain, measured_id, None)

    def check_gain(self, preview: WeighPreview) -> None:
        if preview.delta_g is None:
            return

        issue = Issue(
            code="heavier",
            kind="warning",
            field="gross_g",
            message=f"This leaves {format_decimal(preview.delta_g)} g more than before.",
        )
        warning = warning_issue(
            issue,
            request=self._request,
            scope=f"filament.weigh:{self._spool_id}",
            current_basis=fingerprint(
                {
                    "revision": self._details.stock.stock_revision,
                    "tare": self._details.saved_tare_g,
                    "before": preview.before.model_dump(mode="json"),
                    "prints": [one.attempt_id for one in preview.prints],
                }
            ),
        )
        if warning:
            raise ConflictError(
                warning.message,
                code="question_changed",
                issues=[warning],
                context={"preview": preview.model_dump(mode="json")},
            )

    def _answer(
        self,
        question: WeighQuestion | None,
        saved: _Saved | None,
        measured_id: UUID | None,
        below_empty_by_g: Decimal | None,
    ) -> WeighPreview:
        in_question: Sequence[PrintInQuestion] = self._running or [
            one for one in self._waiting if one.attempt_id != self._said.settled_id
        ]

        if measured_id is not None:
            # It can be partly confirmed already, with "Don't know yet" for this spool.
            in_question = self._prints(
                [hold for hold in self._before.holds if hold.print_id == measured_id],
                is_running=False,
            )

        if self._request.legacy:
            paired = saved.with_print if saved else None
            used_g = paired.used_g if paired else None
            other_open = paired is not None and not paired.is_complete
        else:
            suggestion = saved.reading.suggestion if saved and measured_id else None
            used_g = suggestion.used_g if suggestion else None
            other_open = measured_id is not None and any(
                line.spool_id != self._spool_id
                for line in spools.spools_of_print(self._session, measured_id)
            )

        return WeighPreview(
            spool=SpoolRefOut.of(self._details.stock),
            question=question,
            before=AmountOut.of(self._before),
            after=None if saved is None else AmountOut.of(saved.after),
            reading_net_g=None if saved is None else saved.reading.reading_net_g,
            delta_g=None if saved is None else saved.reading.delta_g,
            not_counted=None if saved is None else saved.reading.not_counted,
            holds=holds_out(self._session, self._spool_id, self._before.holds),
            prints=list(in_question),
            used_g=used_g,
            other_spool_stays_open=other_open,
            below_empty_by_g=below_empty_by_g,
            measures=None if saved is None else saved.measures,
            plan=None if saved is None else saved.plan,
        )

    def _below_empty_by(self) -> Decimal | None:
        gross_g = self._request.gross_g
        tare_g = self._request.tare_g

        if tare_g is None:
            tare_g = self._details.saved_tare_g

        if gross_g is None or tare_g is None or gross_g >= tare_g:
            return None

        return tare_g - gross_g

    # --- Saving ---

    def save(self, actor: Actor, request_key: str) -> WeighResult:
        paired_id = self._print_to_save() if self._request.legacy else None
        saved = self._store(actor, paired_id, request_key)
        reading = saved.reading
        assert reading.weigh_in_id is not None  # noqa: S101 - it was really stored

        printer.read_open_usage(self._session)
        self._session.flush()
        event_id = _entry_of(self._session, self._spool_id, reading.weigh_in_id)
        measures = saved.measures
        if not self._request.legacy and self._request.for_attempt_id is None and not self._running:
            offer = from_weighing.offer_measurement(self._session, reading)
            if offer:
                measures = MeasuredOut(
                    used_g=offer.used_g,
                    reason=None,
                    attempt_id=offer.attempt_id,
                    name=offer.name,
                    version=offer.version,
                    basis=offer.basis,
                )

        return WeighResult(
            spool=SpoolRefOut.of(self._details.stock),
            event_id=event_id,
            undo=UndoRef(kind="filament", id=event_id),
            weigh_in_id=reading.weigh_in_id,
            before=AmountOut.of(self._before),
            after=AmountOut.of(saved.after),
            reading_net_g=reading.reading_net_g,
            delta_g=reading.delta_g,
            not_counted=reading.not_counted,
            saved_with=confirmed_already(self._session, self._request)
            if saved.with_print is None
            else _saved_with(saved.with_print),
            measures=measures,
            plan=saved.plan,
        )

    def _print_to_save(self) -> UUID | None:
        """The print of the owner's "Yes", also when it was confirmed in the meantime."""
        if not self._request.use_for_print:
            return None

        if self._request.seen_attempt_id is None:
            if self._measured_id is None:
                # Never the weighing alone without a word: nobody can tell which print was meant.
                raise ConflictError(
                    "This weighing doesn't show what a print used.", code="print_not_measured"
                )

            return self._measured_id

        # Merged into another record since, and that one is confirmed: an open one would have been
        # asked about by its own ID. So there is nothing left to save the weighing with.
        known = printer.print_answers(self._session, [self._request.seen_attempt_id])

        return next(iter(known), None)

    def _store(self, actor: Actor, attempt_id: UUID | None, request_key: str) -> _Saved:
        """``attempt_id``: the print that gets what this weighing shows."""
        session, request = self._session, self._request
        with_print = None

        if attempt_id is None:
            reading = spools.record_reading(session, actor, self._spool_id, self._new_reading())
        else:
            with_print = printer.confirm_from_weighing(
                session, actor, self._spool_id, attempt_id, self._new_reading(), request_key
            )
            reading = with_print.reading

        session.flush()

        return _Saved(
            reading=reading,
            after=self._free(),
            with_print=with_print,
            measures=None
            if request.for_attempt_id is None or not reading.is_latest or reading.not_counted
            else self._measures(request.for_attempt_id),
            plan=plan_of_spool(session, self._spool_id),
        )

    def _new_reading(self) -> NewReading:
        request = self._request

        return NewReading(
            gross_g=request.gross_g,
            rough_net_g=request.stated_net_g,
            tare_g=request.tare_g,
            when=self._said.when,
            during_attempt_id=self._said.attempt_id,
            place_at=place_in_history(self._session, self._details.stock),
            corrects_amount=request.corrects_amount,
            note=request.note,
            retain_uncounted=request.retain_uncounted and not request.legacy,
            gain_checked_by_form=True,
        )

    # --- Facts ---

    def _free(self) -> FreeFilament:
        return spools.free_filament(self._session, [self._spool_id], demo_now=self._demo_now)[
            self._spool_id
        ]

    def _holds_without_answers(self) -> Sequence[Hold]:
        """What holds the spool once it has a newer amount than the last one.

        The answer "After it ended" was about the last weighing only. Until the end is known, the
        print can go on using the spool, but the last amount hides its hold. The amount that is
        typed here is never kept, and says nothing by itself.
        """
        place_at = place_in_history(self._session, self._details.stock)
        newer = NewReading(rough_net_g=Decimal(0), place_at=place_at)

        with leaving_nothing(self._session):
            spools.record_reading(self._session, OWNER, self._spool_id, newer)
            self._session.flush()

            return self._free().holds

    @cached_property
    def _saved_alone(self) -> _Saved:
        """What the weighing does without a print."""
        with leaving_nothing(self._session):
            return self._store(OWNER, None, "preview")

    @cached_property
    def _measured_id(self) -> UUID | None:
        """The one print whose use this weighing shows. Not when the form of a print asks."""
        is_asked = self._request.for_attempt_id is None and not self._running
        suggestion = self._saved_alone.reading.suggestion

        if not is_asked or suggestion is None or len(suggestion.prints) != 1:
            return None

        measured_id = suggestion.prints[0].attempt_id

        return None if measured_id == self._said.settled_id else measured_id

    def _measures(self, attempt_id: UUID) -> MeasuredOut:
        found = spools.measured_by_weighing(self._session, attempt_id).get(self._spool_id)

        match found:
            case Measured(used_g=used_g):
                return MeasuredOut(used_g=used_g, reason=None)
            case NotMeasured(reason=reason):
                return MeasuredOut(used_g=None, reason=reason)
            case _:
                # The print doesn't surely use this spool, so the weighing says nothing about it.
                return MeasuredOut(used_g=None, reason=None)

    def _prints(self, holds: Sequence[Hold], *, is_running: bool) -> list[PrintInQuestion]:
        """Each print once. One that surely uses the spool goes first, then the oldest."""
        per_print: dict[UUID, list[Hold]] = {}

        for hold in holds:
            if hold.print_id is not None:
                per_print.setdefault(hold.print_id, []).append(hold)

        # A hand log with no named spool holds no stock. An explicit timing
        # answer about it still belongs to this weighing, even across a merge.
        seen = self._request.seen_attempt_id
        if is_running and seen and seen not in per_print and self._request.when is not None:
            for manual in printer.running_manual(self._session):
                if (
                    manual.id == seen
                    and manual.simulated == self._details.stock.simulated
                    and not any(
                        line.get("spool_id")
                        for line in (manual.waiting_result or {}).get("lines") or manual.usage_lines
                    )
                ):
                    per_print[seen] = []
                    break
        answers = printer.print_answers(self._session, per_print.keys())
        found = [
            PrintInQuestion(
                attempt_id=print_id,
                name=answer.name,
                started_at=answer.started_at,
                is_certain=any(hold.is_certain for hold in per_print[print_id]),
                has_estimate=bool(per_print[print_id])
                and all(hold.held_as is not HeldAs.WHOLE_SPOOL for hold in per_print[print_id]),
                can_have_ended=is_running and not answer.status_is_fresh,
                result_known=answer.result_known,
                same_print_open=answer.same_print_open,
            )
            for print_id, answer in answers.items()
        ]

        return sorted(
            found,
            key=lambda one: (
                not one.is_certain,
                one.started_at is None,
                one.started_at,
                one.attempt_id,
            ),
        )


def _saved_with(of_print: WeighedPrint) -> SavedWithPrint:
    return SavedWithPrint(
        attempt_id=of_print.attempt_id,
        name=of_print.name,
        used_g=of_print.used_g,
        is_complete=of_print.is_complete,
    )


def _entry_of(session: Session, spool_id: UUID, weigh_in_id: UUID) -> UUID:
    entries, _ = activity.list_events(
        session, ActivityFilter(item_ids=(spool_id,), actions=_ENTRIES), limit=10
    )

    return next(one.id for one in entries if one.facts.get("weigh_in_id") == str(weigh_in_id))
