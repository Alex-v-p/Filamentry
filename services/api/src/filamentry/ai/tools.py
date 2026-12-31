"""The closed list of things a question can lead to, and the answers of the library and the planner.

The model picks one kind and fills in the words of the question. Everything after that is a function
over the public services of the other modules, which only reads. There is deliberately no kind that
changes something, controls a printer, runs a command or writes SQL: a change of the library is only
proposed (``library_changes``), and a printer command is refused.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy.orm import Session

from filamentry.ai.contracts import ChangeSort
from filamentry.ai.replies import Reply
from filamentry.ai.schemas_ask import (
    AnswerLink,
    AnswerSource,
    AnswerWarning,
    ChosenFilter,
    Line,
    QuestionFilters,
    SpoolAmount,
    TextBy,
    WordTakenFor,
    WrittenAnswer,
    count_value,
    grams_value,
    line,
    words_value,
)
from filamentry.ai.text import VisibleText
from filamentry.core.quantities import format_decimal
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.library.contracts import Choice, FitState, LibraryQuery, SizeClass
from filamentry.library.schemas_browse import ModelSummary
from filamentry.planner import service as planner
from filamentry.planner.contracts import (
    CannotJudge,
    CannotJudgeCode,
    MaterialState,
    MaterialVerdict,
    ModelNeeds,
    PlanFacts,
    PlateRef,
    PrintRef,
    Shortfall,
    SpoolRef,
    TimesLimit,
)
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintEnd
from filamentry.spools import service as spools
from filamentry.spools.contracts import SpoolStock
from filamentry.spools.free_filament_types import HeldAs

_MOST_GRAMS = 10_000


# ── What the model may choose ───────────────────────────────────────────────────────────────────
class Intent(StrEnum):
    SEARCH_LIBRARY = "search_library"
    FIND_PLATES = "find_plates"
    COMPARE_VERSIONS = "compare_versions"
    EXPLAIN_SPOOL_FIT = "explain_spool_fit"
    IS_THERE_ENOUGH = "is_there_enough"
    PRINT_STATUS = "print_status"
    SUGGEST_TAGS = "suggest_tags"
    CHANGE_LIBRARY = "change_library"
    PRINTER_COMMAND = "printer_command"
    NOT_ABOUT_THE_APP = "not_about_the_app"


DESCRIPTIONS = {
    Intent.SEARCH_LIBRARY: "Find models by words, tag, collection, material, colour, size or fit.",
    Intent.FIND_PLATES: "Find parts within a limit of grams, by material and colour.",
    Intent.COMPARE_VERSIONS: "Which revision of a model fit, and what changed between revisions.",
    Intent.EXPLAIN_SPOOL_FIT: "Why a job or a model doesn't fit on the filament there is.",
    Intent.IS_THERE_ENOUGH: "Whether there is enough filament for a model.",
    Intent.PRINT_STATUS: "Whether something is wrong with a print.",
    Intent.SUGGEST_TAGS: "Suggest tags for models.",
    Intent.CHANGE_LIBRARY: (
        "Propose one change of the library: a new collection, models into or out of a collection, "
        "or one tag for several models. The owner decides."
    ),
    Intent.PRINTER_COMMAND: "The owner wants a printer to do something. This is never done.",
    Intent.NOT_ABOUT_THE_APP: "Anything that isn't about the owner's models, prints or filament.",
}

type Term = Annotated[VisibleText, Field(min_length=1, max_length=100)]


class TakenFor(Reply):
    word: Term
    filter: Term


class Arguments(Reply):
    """The words of the question. Which of them count depends on the kind."""

    # How the owner named the model. None: he didn't.
    model_text: Term | None = None

    # For finding models and plates.
    text: Annotated[VisibleText, Field(max_length=200)] | None = None
    tags: Annotated[list[Term], Field(max_length=20)] = Field(default_factory=list)
    collection: Term | None = None
    material: Term | None = None
    colour_name: Term | None = None
    fit: FitState | None = None
    size: SizeClass | None = None
    favourites_only: bool = False
    max_grams: (
        Annotated[Decimal, Field(gt=0, le=_MOST_GRAMS, max_digits=7, decimal_places=2)] | None
    ) = None
    taken_for: Annotated[list[TakenFor], Field(max_length=10)] = Field(default_factory=list)
    unused_words: Annotated[list[Term], Field(max_length=20)] = Field(default_factory=list)

    # For a change of the library.
    change: ChangeSort | None = None
    is_taken_out: bool = False  # out of the collection instead of into it
    name: Term | None = None  # of the new collection, or the tag
    models_text: Term | None = None  # which models it is about


class AskReply(Reply):
    intent: Intent
    args: Arguments = Field(default_factory=Arguments)

    @model_validator(mode="after")
    def has_its_change(self) -> Self:
        # A refusal here counts as an unusable reply and leads to the repair attempt.
        if self.intent is Intent.CHANGE_LIBRARY and self.args.change is None:
            raise ValueError("Name the sort of change.")

        return self


# ── Printer commands ────────────────────────────────────────────────────────────────────────────
_POLITE = (
    r"(?:(?:please|now|then|also|and|ok|hey|just|kun je|kan je|wil je|"
    r"(?:can|could|would|will) you|i want you to|i'd like you to)\s+)*"
)
_ACT = (
    r"(?:pause|stop|start|resume|restart|cancel|abort|halt|continue|heat|preheat|cool|home|"
    r"pauzeer|hervat|annuleer|verwarm|begin)"
)
_THING = (
    r"(?:it|(?:the|this|that|my|a|another|next|current|de|het|deze|die|mijn|every|all)\b.*"
    r"\b(?:prints?|printing|printer|job|plates?|nozzle|bed|hotend|fans?|chamber|taak)|"
    r"print(?:s|ing|er)?|nozzle|bed|plate\s*\w*)"
)
_COMMANDS = re.compile(
    rf"^{_POLITE}(?:{_ACT}\s+(?:up\s+|down\s+|off\s+)?{_THING}\b"
    r"|(?:send|upload|stuur)\b.*\b(?:printer|centauri|elegoo)\b"
    r"|(?:move|set|configure|change|turn|raise|lower)\b.*"
    r"\b(?:nozzle|bed|hotend|fans?|print speed|axis|printer(?:'s)?|temperature)\b"
    r"|print\s+(?:it|this|that|the|another|a|an)\b)",
    re.IGNORECASE,
)
_CLAUSE_END = re.compile(
    r"\s*(?:[;.!?]+(?=\s|$)|,\s*(?:and\s+|then\s+)?|\b(?:and then|and|then|en)\b)\s*", re.IGNORECASE
)


@dataclass(frozen=True)
class WithoutCommands:
    has_command: bool
    # What is left to answer. Empty: it was only a command.
    rest: str


def without_printer_commands(question: str) -> WithoutCommands:
    """Decided before anything is sent: a command never reaches the model as something to do."""
    clauses = [one for one in _CLAUSE_END.split(question) if one.strip()]
    asked = [one for one in clauses if not _COMMANDS.match(one.strip())]

    if len(asked) == len(clauses):
        return WithoutCommands(False, question)

    return WithoutCommands(True, ", ".join(one.strip() for one in asked))


# ── Filters ─────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class _Found:
    filter: ChosenFilter
    word: str  # of the question, for the order


def sample_filament_pair(session: Session, words: str) -> tuple[str, str] | None:
    """Find a whole colour and material pair, even when either name has spaces."""
    wanted = _plain(words)
    ids = library.ranked_models(session, LibraryQuery()).model_ids
    pairs = {
        (_plain(colour), _plain(material)): (colour, material)
        for model in library.model_summaries(session, ids)
        if model.is_demo
        for filament in model.filaments
        if (colour := filament.colour_name) and (material := filament.material)
        if _plain(f"{colour} {material}") == wanted
    }

    return next(iter(pairs.values())) if len(pairs) == 1 else None


def filters_of(
    session: Session,
    question: str,
    args: Arguments,
    *,
    filament_pair: tuple[str, str] | None = None,
) -> QuestionFilters:
    """The filters as the address of the library names them, in the order of the question. A word
    that is no choice of the library is named as not used, never guessed."""
    choices = library.filter_choices(session, LibraryQuery())
    unused = [word for word in args.unused_words if _stands_in(word, question)]
    found: list[_Found] = []

    def choose(name: str, word: str | None, among: Iterable[Choice]) -> None:
        if word is None:
            return

        choice = _choice(word, among)

        if choice is None:
            unused.append(word)
        else:
            found.append(_Found(ChosenFilter(name=name, values=[choice.value]), word))

    colour, material = filament_pair or (args.colour_name, args.material)
    choose("material", material, choices.materials)
    choose("colour", colour, choices.colours)
    choose("collection", args.collection, choices.collections)
    tags = [(word, _choice(word, choices.tags)) for word in args.tags]
    unused += [word for word, choice in tags if choice is None]
    tag_ids = [choice.value for _, choice in tags if choice is not None]

    if tag_ids:
        found.append(_Found(ChosenFilter(name="tag", values=tag_ids), args.tags[0]))

    limit = _gram_limit(question)
    if limit is not None:
        amount, written = limit
        found.append(_Found(ChosenFilter(name="maxg", values=[format_decimal(amount)]), written))

    if args.fit is not None:
        found.append(_Found(ChosenFilter(name="fit", values=[args.fit]), "fit"))

    if args.size is not None:
        found.append(_Found(ChosenFilter(name="size", values=[args.size]), "size"))

    if args.favourites_only:
        found.append(_Found(ChosenFilter(name="fav", values=["1"]), "favourite"))

    if args.text and args.text.strip():
        text = args.text.strip()
        found.append(_Found(ChosenFilter(name="q", values=[text]), text))

    found.sort(key=lambda one: _place_in(question, one.word))
    filters = [one.filter for one in found]

    return QuestionFilters(
        filters=filters,
        taken_for=_taken_for(question, args, filters),
        unused_words=list(dict.fromkeys(unused)),
    )


_GRAM_AMOUNT = re.compile(
    r"(?<![\w.,+-])(?P<number>\d+(?:[.,]\d+)?)\s*(?:grams?|grammen|g)\b", re.I
)
_BELOW = re.compile(r"\b(?:under|less than|below|onder|minder dan)\s+$", re.I)
_DECIMAL_GRAMS = re.compile(r"(\d+)([.,]\d{1,2})?")


def _gram_limit(question: str) -> tuple[Decimal, str] | None:
    amounts = list(_GRAM_AMOUNT.finditer(question))
    if len(amounts) != 1:
        return None

    (amount,) = amounts
    if not _BELOW.search(question[: amount.start()]):
        return None

    written = amount["number"]
    if _DECIMAL_GRAMS.fullmatch(written) is None:
        return None

    grams = Decimal(written.replace(",", "."))

    return (grams, written) if 0 < grams <= _MOST_GRAMS else None


def _choice(word: str, among: Iterable[Choice]) -> Choice | None:
    wanted = _plain(word)

    return next((one for one in among if wanted in (_plain(one.label), _plain(one.value))), None)


def _plain(text: str) -> str:
    return " ".join(text.split()).casefold()


def _place_in(question: str, word: str) -> int:
    place = _plain(question).find(_plain(word))

    return place if place >= 0 else len(question)


def _stands_in(word: str, question: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(_plain(word))}(?!\w)", _plain(question)) is not None


_SMALL = ("small", "smaller", "little", "tiny", "kleine", "klein")


def _taken_for(
    question: str, args: Arguments, filters: Sequence[ChosenFilter]
) -> list[WordTakenFor]:
    by_name = {one.name: one for one in filters}
    found = {
        _plain(one.word): WordTakenFor(word=one.word, filter=by_name[one.filter])
        for one in args.taken_for
        if one.filter in by_name and _stands_in(one.word, question)
    }

    # "Small parts under 50 g": the grams say what small means, so there is no size filter.
    if "maxg" in by_name and "size" not in by_name:
        for word in _SMALL:
            if _stands_in(word, question):
                found.setdefault(word, WordTakenFor(word=word, filter=by_name["maxg"]))

    return list(found.values())


# ── Names ───────────────────────────────────────────────────────────────────────────────────────
def model_link(model: ModelSummary) -> AnswerLink:
    return AnswerLink(kind="model", id=model.id, name=model.name, code=None, is_demo=model.is_demo)


def summary_of(session: Session, model_id: UUID) -> ModelSummary | None:
    return next(iter(library.model_summaries(session, [model_id])), None)


# ── Filament: "Why can't I fit this job?" and "Is there enough?" ────────────────────────────────
def filament_answer(session: Session, model: ModelSummary, *, is_new: bool) -> WrittenAnswer | None:
    """Every figure is the planner's or that of ``spools``. The sentences are the app's own, so
    none of them depends on the model. A model without a plate has no estimate, and the planner
    says so. None: the model is gone.

    ``is_new``: asked for one more, so what the plan reserved for this model isn't free for it.
    """
    needs = planner.model_needs(session, [model.id]).get(model.id)

    if needs is None:
        return None

    return _FilamentAnswer(session, model, needs, is_new=is_new).answer()


@dataclass
class _Words:
    title: Line
    sentences: list[Line]
    main_link: AnswerLink | None = None
    amounts: list[SpoolAmount] = field(default_factory=list)
    not_known: list[Line] = field(default_factory=list)


class _FilamentAnswer:
    def __init__(
        self, session: Session, model: ModelSummary, needs: ModelNeeds, *, is_new: bool
    ) -> None:
        self._session = session
        self._model = model
        self._needs = needs
        self._is_new = is_new
        self._stock = {one.spool_id: one for one in spools.list_stock(session)}
        self._plan: PlanFacts | None = planner.plan_facts(session, [model.id]).get(model.id)
        # What the accepted plan holds for this model is only free for the plates in it.
        self._check = planner.SpoolCheck(session, keeps_reservations=not is_new)
        self._used: list[SpoolRef] = []

    def answer(self) -> WrittenAnswer:
        [verdict] = self._check.verdicts([self._needs], loaded_only=False)
        words = self._words(verdict)

        return WrittenAnswer(
            title=words.title,
            sentences=words.sentences,
            amounts=words.amounts,
            warnings=self._warnings(verdict),
            sources=self._sources(),
            not_known=words.not_known,
            main_link=words.main_link,
            other_link=None,
            text_by=TextBy.APP,
        )

    def _words(self, verdict: MaterialVerdict) -> _Words:
        if verdict.state is MaterialState.DOES_NOT_FIT and verdict.shortfall is not None:
            return self._too_little(verdict.shortfall, verdict)

        if verdict.state is MaterialState.CANNOT_JUDGE:
            return self._cannot_tell(verdict.reason)

        if verdict.left_out_optional and not self._is_new:
            shortfall = self._shortfall_of_left_out(verdict)

            if shortfall is not None:
                return self._too_little(shortfall, verdict)

        return self._fits(verdict)

    def _shortfall_of_left_out(self, verdict: MaterialVerdict) -> Shortfall | None:
        """Without its optional plates the model fits. Why one of those doesn't, is a question
        about that plate alone, beside everything that is held."""
        left_out = {part.part_id for part in verdict.left_out_optional}
        asked = [
            self._needs.only(plate)
            for plate in self._needs.plates
            if plate.is_optional and left_out & {part.part_id for part in plate.parts}
        ]
        found = self._check.verdicts(asked, loaded_only=False)

        return next((one.shortfall for one in found if one.shortfall is not None), None)

    # --- It doesn't fit ---

    def _too_little(self, shortfall: Shortfall, verdict: MaterialVerdict) -> _Words:
        filament = _filament(shortfall.colour_name, shortfall.material)
        link = self._to("plan_fixes")

        if shortfall.spool is None:
            return _Words(
                title=line("No ", words_value(filament), " on hand"),
                sentences=[
                    line(
                        model_link(self._model),
                        " needs ",
                        words_value(filament),
                        ". None of your spools has that colour and material.",
                    )
                ],
                main_link=link,
            )

        spool = self._spool(shortfall.spool)
        short = shortfall.short_g
        at_least = " is at least " if shortfall.at_least else " is "
        title = (
            line(spool, " has too little")
            if short is None
            else line(spool, at_least, grams_value(short), " short")
        )
        sentences = []

        if verdict.plates_fitting is not None and verdict.plates_total > 1:
            sentences.append(
                line(
                    count_value(verdict.plates_fitting),
                    " of the ",
                    count_value(verdict.plates_total),
                    " plates of ",
                    model_link(self._model),
                    " fit.",
                )
            )

        plate = model_link(self._model) if shortfall.plate is None else self._plate(shortfall.plate)
        sentences.append(
            line(
                plate,
                " needs ",
                words_value(filament),
                ", and each plate prints from one spool.",
            )
        )

        if shortfall.at_least:
            sentences.append(
                line("How much a print still takes from ", spool, " is unknown, so it can be more.")
            )

        if self._shares_with_other_plates(shortfall, shortfall.spool):
            sentences.append(
                line("Other plates of ", model_link(self._model), " use the same spool.")
            )

        return _Words(title, sentences, link, [self._amount(shortfall, shortfall.spool)])

    def _shares_with_other_plates(self, shortfall: Shortfall, ref: SpoolRef) -> bool:
        """Whether plates without a reservation are in the total too: then the reserved and the
        needed grams alone don't add up to it."""
        stock = self._stock.get(ref.spool_id)

        if stock is None or stock.net_g is None or shortfall.short_g is None:
            return False

        prints_of_filament = sum(
            plate.times
            for plate in self._needs.plates
            if any(
                (one.material, one.colour_name) == (shortfall.material, shortfall.colour_name)
                for one in plate.filaments
            )
        )
        total_g = stock.net_g + shortfall.short_g

        return prints_of_filament > 1 and total_g > stock.reserved_g + shortfall.needed_g

    def _amount(self, shortfall: Shortfall, ref: SpoolRef) -> SpoolAmount:
        stock = self._stock.get(ref.spool_id)
        reserved = None if stock is None else stock.reserved_g
        on_spool = None if stock is None else stock.net_g
        # By the planner's shortage, which also counts the other plates of this model there.
        together = (
            None if on_spool is None or shortfall.short_g is None else on_spool + shortfall.short_g
        )

        return SpoolAmount(
            spool=self._spool(ref),
            on_spool=None if on_spool is None else grams_value(on_spool),
            weighed_at=None if stock is None else stock.measured_at,
            reserved=None if reserved is None else grams_value(reserved),
            needed=grams_value(shortfall.needed_g),
            together=None if together is None else grams_value(together),
            short=None if shortfall.short_g is None else grams_value(shortfall.short_g),
            is_at_least=shortfall.at_least,
            plates=self._plates_on(ref.spool_id),
        )

    def _plates_on(self, spool_id: UUID) -> list[AnswerLink]:
        """The planned prints that hold filament there."""
        free = spools.free_filament(self._session, [spool_id]).get(spool_id)

        if free is None:
            return []

        held = {
            one.planned_run_id: one.label
            for one in free.holds
            if one.held_as is HeldAs.RESERVATION and one.planned_run_id is not None
        }

        return [
            AnswerLink(
                kind="planned_print",
                id=run_id,
                name=label or "Plate",
                code=None,
                is_demo=self._model.is_demo,
            )
            for run_id, label in held.items()
        ]

    # --- Nobody can tell ---

    def _cannot_tell(self, reason: CannotJudge | None) -> _Words:
        if reason is None:
            return _Words(line("I can't tell yet"), [], self._to("model"))

        if reason.code is CannotJudgeCode.SPOOL_IN_USE and reason.spool and reason.print:
            return self._spool_in_use(reason, reason.spool)

        if reason.code is CannotJudgeCode.NEVER_WEIGHED and reason.spool is not None:
            spool = self._spool(reason.spool)

            return _Words(
                line("I can't tell yet"),
                [line("Nobody weighed ", spool, " yet.")],
                self._to("weigh_spool", reason.spool),
                not_known=[line("How much is on ", spool)],
            )

        if reason.code is CannotJudgeCode.CHECK_RAN_OUT:
            sentence = line("Working it out took too long.")
            return _Words(line("I can't tell yet"), [sentence], self._to("model"))

        name = model_link(self._model)
        about = (
            line(name) if reason.plate is None else line(self._plate(reason.plate), " of ", name)
        )
        sentence = [*about, *line(_MISSING.get(reason.code, " misses a number the planner needs."))]

        return _Words(
            line("I can't tell yet"),
            [sentence],
            self._to("add_estimate"),
            not_known=[[*line("What the planner needs for "), *about]],
        )

    def _spool_in_use(self, reason: CannotJudge, ref: SpoolRef) -> _Words:
        """The four sentences of D8 about filament that isn't free. Never with free grams."""
        assert reason.print is not None  # noqa: S101 - the caller checked it
        spool, name = self._spool(ref), self._print(reason.print)
        self._used.append(ref)
        weigh = line("Weigh it after the print, or confirm the print with its grams.")
        title = line("Can't say yet")
        needed = (
            []
            if reason.needed_g is None
            else [
                line(
                    model_link(self._model), " needs ", grams_value(reason.needed_g), " with spare."
                )
            ]
        )
        others = []

        if not reason.is_only_spool:
            filament = _filament(reason.colour_name, reason.material)
            others = [line("No other ", words_value(filament), " spool has enough free.")]

        # A print that ended and is confirmed only holds a spool while its grams are unknown.
        answers = printer.print_answers(self._session, [reason.print.attempt_id])
        known = answers.get(reason.print.attempt_id)

        if known is not None and known.usage_confirmed:
            sentence = line("How much ", name, " used is unknown. Weigh ", spool, ".")
            return _Words(title, [sentence], self._to("weigh_spool", ref))

        if reason.print.end is PrintEnd.ENDED:
            sentences = [
                line("Confirm the print of ", name, " first, with its grams."),
                line("Until then nobody knows what is left on ", spool, "."),
            ]
            link = AnswerLink(
                kind="print_to_confirm",
                id=reason.print.attempt_id,
                name=name.name,
                code=None,
                is_demo=name.is_demo,
            )

            return _Words(title, sentences, link)

        if reason.print.end is PrintEnd.NOT_KNOWN:
            printing = line(name, " may still be using ", spool, ".")
        else:
            printing = line(
                name, " is still printing from ", spool, ", and how much it uses is unknown."
            )

        return _Words(title, [*needed, printing, *others, weigh], self._to("printer"))

    # --- It fits ---

    def _fits(self, verdict: MaterialVerdict) -> _Words:
        name = model_link(self._model)
        without: Line = []

        if verdict.left_out_optional:
            parts = [part.name or "an optional part" for part in verdict.left_out_optional]
            without = line(" without ", words_value(", ".join(parts)))

        if self._plan is not None and not self._is_new:
            sentences = [
                [*line(name), *without, *line(" is in your plan.")],
                line(
                    "Its ",
                    count_value(len(self._plan.plates)),
                    " planned plates have their filament reserved."
                    if len(self._plan.plates) != 1
                    else " planned plate has its filament reserved.",
                )
                if all(one.reserved_g is not None for one in self._plan.plates)
                else line("Not every planned plate has its filament reserved."),
            ]

            return _Words(line("It fits"), sentences, self._to("plan"))

        if not self._is_new and self._has_no_time():
            sentence = line("There is filament for ", name, ", but no visit within a week fits it.")

            return _Words(line("No visit fits within 7 days"), [sentence], self._to("plan"))

        sentences = [[*line("There is enough filament for "), *line(name), *without, *line(".")]]
        left = verdict.least_left

        if left is not None and not verdict.colour_change_waste_missing:
            sentences.append(
                line(
                    "It takes ",
                    grams_value(left.needed_g),
                    " with spare from ",
                    self._spool(left.spool),
                    ".",
                )
            )

        return _Words(line("It fits"), sentences, self._to("model"))

    def _has_no_time(self) -> bool:
        plates = {
            one.plate_id: one for one in imports.plates_for_model(self._session, self._model.id)
        }
        durations = []

        for need in self._needs.needed_plates:
            plate = None if need.plate is None else plates.get(need.plate.plate_id)

            if plate is None or not plate.duration_s:
                return False

            durations += [plate.duration_s] * need.times

        times = planner.first_moment(self._session, durations, copies=1)

        return times.limited is TimesLimit.NONE_WITHIN_7_DAYS and not times.prints

    # --- What goes with the figures ---

    def _warnings(self, verdict: MaterialVerdict) -> list[AnswerWarning]:
        """Also beside "11 of the 12 plates fit": that never stands without them."""
        found = []

        for used in self._plan.spools_in_use if self._plan is not None else ():
            name = self._print(used.print)
            listed = _listed([self._spool(ref) for ref in used.spools])
            them = "them" if len(used.spools) > 1 else "it"

            if used.is_confirmed:
                code = "used_unknown_grams"
                sentence = [
                    *line("How much ", name, " used of "),
                    *listed,
                    *line(f" is unknown. Weigh {them}."),
                ]
            elif used.print.end is PrintEnd.ENDED:
                code = "used_not_confirmed"
                sentence = [
                    *line(name, " used "),
                    *listed,
                    *line(f". Weigh {them}, or confirm the print with its grams."),
                ]
            elif used.print.end is PrintEnd.NOT_KNOWN:
                code = "may_be_using"
                sentence = [
                    *line(name, " may still be using "),
                    *listed,
                    *line(f". Weigh {them} after it."),
                ]
            else:
                code = "is_using"
                sentence = [
                    *line(name, " is using "),
                    *listed,
                    *line(f". Weigh {them} after it."),
                ]

            found.append(AnswerWarning(code=code, line=sentence))

        if verdict.colour_change_waste_missing:
            found.append(
                AnswerWarning(
                    code="waste_not_included",
                    line=line("Colour-change waste probably not included"),
                )
            )

        samples = [one for one in self._stock.values() if one.simulated and not one.retired]

        if samples and not self._model.is_demo:
            noun = " sample spool" if len(samples) == 1 else " sample spools"
            found.append(
                AnswerWarning(
                    code="without_sample_spools",
                    line=line("Without ", count_value(len(samples)), noun),
                )
            )

        return found

    def _sources(self) -> list[AnswerSource]:
        planned = [
            AnswerSource(kind="planner", id=None, line=line("Worked out by the planner, not by AI"))
        ]
        seen = {ref.spool_id: ref for ref in self._used}

        return planned + [
            AnswerSource(
                kind="spool", id=spool_id, line=line(self._spool(ref), *self._left_on(ref))
            )
            for spool_id, ref in seen.items()
        ]

    def _left_on(self, ref: SpoolRef) -> tuple[str, ...]:
        stock: SpoolStock | None = self._stock.get(ref.spool_id)

        return (", never weighed",) if stock is not None and stock.net_g is None else ()

    # --- Links ---

    def _print(self, ref: PrintRef) -> AnswerLink:
        known = printer.print_answers(self._session, [ref.attempt_id]).get(ref.attempt_id)

        return AnswerLink(
            kind="print",
            id=ref.attempt_id,
            name=ref.name or "The print",
            code=None,
            is_demo=known is not None and known.simulated,
        )

    def _plate(self, ref: PlateRef) -> AnswerLink:
        return AnswerLink(
            kind="plate",
            id=ref.plate_id,
            name=ref.name,
            code=ref.number,
            is_demo=self._model.is_demo,
        )

    def _spool(self, ref: SpoolRef) -> AnswerLink:
        stock = self._stock.get(ref.spool_id)

        if ref.spool_id not in {one.spool_id for one in self._used}:
            self._used.append(ref)

        return AnswerLink(
            kind="spool",
            id=ref.spool_id,
            name=ref.label,
            code=ref.code,
            is_demo=stock is not None and stock.simulated,
        )

    def _to(self, kind: str, spool: SpoolRef | None = None) -> AnswerLink:
        """What the main button opens. The page has the words of it."""
        if spool is not None:
            return self._spool(spool).model_copy(update={"kind": kind})

        return model_link(self._model).model_copy(update={"kind": kind})


_MISSING = {
    CannotJudgeCode.NO_FILE: " has no file yet, so the planner doesn't know what it needs.",
    CannotJudgeCode.NO_ESTIMATE: " has no estimate, so the planner doesn't know what it needs.",
    CannotJudgeCode.INCOMPLETE_ESTIMATE: " has an estimate that misses a filament.",
    CannotJudgeCode.OLD_ESTIMATE: " has an estimate of an older file.",
    CannotJudgeCode.NOT_CONFIRMED: " has an estimate that you didn't confirm yet.",
    CannotJudgeCode.NO_MATERIAL: " has no material, so the planner can't choose a spool.",
    CannotJudgeCode.NO_COLOUR: " has no colour, so the planner can't choose a spool.",
    CannotJudgeCode.TOO_FEW_PIECES: " has plates with too few pieces of a part.",
}


def _filament(colour: str | None, material: str | None) -> str:
    return " ".join(word for word in (colour, material) if word) or "filament"


def _listed(links: Sequence[AnswerLink]) -> Line:
    listed: Line = []

    for position, one in enumerate(links):
        if position:
            listed += line(" and " if position == len(links) - 1 else ", ")

        listed.append(one)

    return listed
