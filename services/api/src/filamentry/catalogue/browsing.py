"""The list of models with every filter of the library page, and the numbers behind the choices.

The library answers its own filters. Here are the ones it can't know: what fits the spools on hand,
the grams a plate needs and what kind of estimate there is.
"""

from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.catalogue.address import CataloguePage, CatalogueView
from filamentry.catalogue.gram_filter import (
    estimate_choices_of,
    matching_plates,
    total_needed,
)
from filamentry.catalogue.prints import unconfirmed_prints
from filamentry.catalogue.schemas import (
    CatalogueChoices,
    CatalogueContents,
    CatalogueList,
    OnHandCounts,
    SavedSearchCount,
)
from filamentry.catalogue.typed_colours import with_typed_filaments
from filamentry.core.clock import local_timezone, utc_now
from filamentry.library import service as library
from filamentry.library.contracts import (
    NOT_PRINTED,
    UNKNOWN,
    Choice,
    FilterChoices,
    LibraryQuery,
    LibrarySort,
    Ranking,
    ResultLayout,
    UnconfirmedPrint,
)
from filamentry.library.saved_filters import EstimateChoice, SavedFilters, SavedSort
from filamentry.library.schemas_names import SavedSearchOut
from filamentry.planner import service as planner
from filamentry.planner.contracts import MaterialState, MaterialVerdict, ModelNeeds
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind

_LAST = {NOT_PRINTED: 1, UNKNOWN: 2}


class Browser:
    """Answers questions about one moment of the library.

    What a filter needs is read once for every model, and only when a filter asks for it: one page
    asks the same about many models, and the contents list about many searches. All checks of the
    spools share one time limit, which starts here.
    """

    def __init__(self, session: Session) -> None:
        self.session = session
        self.spool_check = planner.SpoolCheck(session, keeps_reservations=True)
        self.cache = library.ModelCache()
        self._needs: dict[UUID, ModelNeeds] = {}
        self._verdicts: dict[bool, dict[UUID, MaterialVerdict]] = {False: {}, True: {}}
        self._days: tuple[date, date | None] | None = None
        self._unconfirmed: tuple[UnconfirmedPrint, ...] | None = None

    # --- What the filters go by ---

    def needs(self, model_ids: Collection[UUID]) -> dict[UUID, ModelNeeds]:
        missing = [model_id for model_id in model_ids if model_id not in self._needs]

        if missing:
            self._needs |= planner.model_needs(self.session, missing)

        return {one: self._needs[one] for one in model_ids if one in self._needs}

    def verdicts(
        self, model_ids: Collection[UUID], *, loaded_only: bool
    ) -> dict[UUID, MaterialVerdict]:
        known = self._verdicts[loaded_only]
        missing = [model_id for model_id in model_ids if model_id not in known]

        if missing:
            needs = list(self.needs(missing).values())
            checked = self.spool_check.verdicts(needs, loaded_only=loaded_only)
            known |= {verdict.model_id: verdict for verdict in checked}

        return {one: known[one] for one in model_ids if one in known}

    def query(self, view: SavedFilters, *, for_choices: bool = False) -> LibraryQuery:
        """The library's part of the filters, on the right day and with the waiting prints."""
        query = view.query()
        uses_prints = (
            query.sort is LibrarySort.LAST_PRINTED
            or query.printers
            or query.last_results
            or query.printed_within is not None
        )

        if self._days is None:
            self._days = _days(self.session)

        unconfirmed: tuple[UnconfirmedPrint, ...] = ()

        if for_choices or uses_prints:
            if self._unconfirmed is None:
                self._unconfirmed = unconfirmed_prints(self.session)

            unconfirmed = self._unconfirmed

        today, demo_today = self._days

        return replace(query, today=today, demo_today=demo_today, unconfirmed=unconfirmed)

    # --- The filters that the library doesn't know ---
    #
    # One order everywhere: the library's filters, then those of this module, and only then the
    # search words are judged, among what is left. So a number always equals what its list shows.

    def candidates(self, view: SavedFilters) -> list[UUID]:
        """The models that pass every filter of the library, whatever the words, by last opened."""
        query = replace(self._library_query(view), text=None)

        return list(library.ranked_models(self.session, query, cache=self.cache).model_ids)

    def worded(self, view: SavedFilters, model_ids: Collection[UUID]) -> list[UUID]:
        """Those of these models that the search words show; without words all of them."""
        if not (view.text and view.text.strip()):
            return list(model_ids)

        query = self._library_query(view)
        found = library.ranked_models(self.session, query, among=model_ids, cache=self.cache)

        return list(found.model_ids)

    def matching(self, view: SavedFilters) -> list[UUID]:
        """The models that the list with these filters shows."""
        return self.worded(view, self.passes_own(view, self.candidates(view)))

    def _library_query(self, view: SavedFilters) -> LibraryQuery:
        """By last opened. With "Filament needed" on, material and colour are about the same
        filament as the grams, so they are left to the plates."""
        query = replace(self.query(view), sort=LibrarySort.RECENT, reverse=False)

        if view.max_grams is not None:
            query = replace(query, materials=(), colours=())

        return query

    def passes_own(self, view: SavedFilters, model_ids: Collection[UUID]) -> list[UUID]:
        """Those of these models that pass the filters about grams, estimates and spools."""
        left = list(model_ids)

        if view.max_grams is not None:
            needs = self.needs(left)
            left = [one for one in left if one in needs and matching_plates(needs[one], view)]

        if view.estimates:
            needs = self.needs(left)
            wanted = set(view.estimates)
            left = [
                one for one in left if one in needs and wanted & estimate_choices_of(needs[one])
            ]

        if view.fits_on_hand is not None:
            verdicts = self.verdicts(left, loaded_only=view.loaded_only)
            left = [
                one for one in left if one in verdicts and verdicts[one].state is MaterialState.FITS
            ]

        return left

    def ranking(self, view: SavedFilters) -> Ranking:
        """The models that pass every filter, in the asked order."""
        query = self.query(view)
        has_own_filter = (
            view.max_grams is not None or bool(view.estimates) or view.fits_on_hand is not None
        )

        if not has_own_filter:
            found = library.ranked_models(self.session, query, cache=self.cache)
        else:
            if view.max_grams is not None:
                query = replace(query, materials=(), colours=())

            among = self.passes_own(view, self.candidates(view))
            found = library.ranked_models(self.session, query, among=among, cache=self.cache)

        if view.sort is not SavedSort.LEAST_FILAMENT:
            return found

        return self._least_filament_first(found, reverse=view.reverse)

    def _least_filament_first(self, found: Ranking, *, reverse: bool) -> Ranking:
        """By the total of the needed plates. A total with an unknown part stays last both ways."""
        # One clear match stands first with what is related to it, whatever the order is.
        if found.search is not None and found.search.layout is ResultLayout.ONE:
            return found

        by_name = library.ranked_models(
            self.session,
            LibraryQuery(sort=LibrarySort.NAME, include_archived=True),
            among=found.model_ids,
        ).model_ids
        needs = self.needs(by_name)
        totals = {one: total_needed(needs[one]) for one in by_name if one in needs}
        known = [one for one in by_name if one in totals and totals[one].is_complete]
        unknown = [one for one in by_name if one not in known]
        # ``sorted`` keeps equal ones in the order of their names, in both directions.
        known.sort(key=lambda one: totals[one].known_g or 0, reverse=reverse)

        return replace(found, model_ids=(*known, *unknown))


def _days(session: Session) -> tuple[date, date | None]:
    """Today for own prints, and the day of the recording for those of the demo."""
    source = printer.source_state(session)
    demo_today = None

    if source.kind is SourceKind.DEMO:
        demo_today = source.now.astimezone(local_timezone()).date()

    return utc_now().astimezone(local_timezone()).date(), demo_today


# --- The answers ----------------------------------------------------------------------------------


def list_models(session: Session, page: CataloguePage) -> CatalogueList:
    ranking = Browser(session).ranking(page)
    shown = ranking.model_ids[page.offset : page.offset + page.limit]

    return CatalogueList(
        items=with_typed_filaments(
            session, library.model_summaries(session, shown, ranking.reasons)
        ),
        total=len(ranking.model_ids),
        limit=page.limit,
        offset=page.offset,
        search=ranking.search,
    )


def choices(session: Session, view: CatalogueView) -> CatalogueChoices:
    """Per choice what is left with it, while the other filters stay as they are."""
    browser = Browser(session)
    query = browser.query(view, for_choices=True)
    has_own_filter = (
        view.max_grams is not None or bool(view.estimates) or view.fits_on_hand is not None
    )

    if not has_own_filter:
        found = library.filter_choices(session, query, cache=browser.cache)
    else:
        # Every model that the filters of this module leave, also the ones that another filter of
        # the library hides now: its other choices are about those.
        everything = library.ranked_models(
            session, _without_filters(query), cache=browser.cache
        ).model_ids
        among = browser.passes_own(view, everything)

        if view.max_grams is not None:
            query = replace(query, materials=(), colours=())

        found = _with_every_choice(
            library.filter_choices(session, query, among=among, cache=browser.cache),
            library.filter_choices(session, query, cache=browser.cache),
        )

    if view.max_grams is not None:
        found = replace(
            found,
            materials=_filament_counts(browser, view, found.materials, "materials"),
            colours=_filament_counts(browser, view, found.colours, "colours"),
        )

    return CatalogueChoices(
        total=found.total,
        library=found,
        estimates=_estimate_counts(browser, view),
        on_hand=_on_hand_counts(browser, view),
    )


def _with_every_choice(counted: FilterChoices, everything: FilterChoices) -> FilterChoices:
    """What gives nothing stays a choice with 0. The library only lists what its models have."""

    def filled_up(name: str) -> tuple[Choice, ...]:
        shown: tuple[Choice, ...] = getattr(counted, name)
        known = {choice.value for choice in shown}
        missing = [
            replace(choice, count=0)
            for choice in getattr(everything, name)
            if choice.value not in known
        ]
        choices = [*shown, *missing]

        # Unknown and "Not printed yet" stand last.
        return tuple(sorted(choices, key=lambda choice: _LAST.get(choice.value, 0)))

    return replace(
        counted,
        materials=filled_up("materials"),
        colours=filled_up("colours"),
        creators=filled_up("creators"),
        printers=filled_up("printers"),
    )


def _without_filters(query: LibraryQuery) -> LibraryQuery:
    """Everything of the list that is open, whatever the filters are."""
    return LibraryQuery(
        include_archived=query.include_archived,
        archived_only=query.archived_only,
        recent_only=query.recent_only,
    )


def _filament_counts(
    browser: Browser, view: CatalogueView, known: Sequence[Choice], name: str
) -> tuple[Choice, ...]:
    """Material, colour and grams are about one filament, so these go by the plates."""
    return tuple(
        replace(
            choice,
            count=len(browser.matching(view.model_copy(update={name: (choice.value,)}))),
        )
        for choice in known
    )


def _estimate_counts(browser: Browser, view: CatalogueView) -> list[Choice]:
    return [
        Choice(
            value=choice,
            label=choice,
            count=len(browser.matching(view.model_copy(update={"estimates": (choice,)}))),
        )
        for choice in EstimateChoice
    ]


def _on_hand_counts(browser: Browser, view: CatalogueView) -> OnHandCounts | None:
    """As many as each section of "Fits filament on hand" shows."""
    if view.fits_on_hand is None:
        return None

    others = view.model_copy(update={"fits_on_hand": None})
    left = browser.passes_own(others, browser.candidates(others))
    verdicts = browser.verdicts(left, loaded_only=view.loaded_only)

    def count(state: MaterialState) -> int:
        in_state = [one for one, verdict in verdicts.items() if verdict.state is state]

        return len(browser.worded(others, in_state))

    return OnHandCounts(
        fits=count(MaterialState.FITS),
        cannot_judge=count(MaterialState.CANNOT_JUDGE),
        does_not_fit=count(MaterialState.DOES_NOT_FIT),
    )


def _without_lost(saved: SavedSearchOut) -> SavedFilters:
    """The page of a saved search runs without its deleted tags and collections (board G52.9)."""
    lost = {one.id for one in saved.lost_filters}

    return saved.filters.model_copy(
        update={
            field: tuple(one for one in getattr(saved.filters, field) if one not in lost)
            for field in ("tag_ids", "collection_ids")
        }
    )


def contents(session: Session) -> CatalogueContents:
    """Every number equals the models that its list shows."""
    browser = Browser(session)

    return CatalogueContents(
        counts=library.library_counts(session),
        collections=library.list_collections(session),
        saved_searches=[
            SavedSearchCount(
                id=saved.id,
                name=saved.name,
                version=saved.version,
                models=len(browser.ranking(_without_lost(saved)).model_ids),
                lost_filters=saved.lost_filters,
            )
            for saved in library.list_saved_searches(session)
        ],
    )
