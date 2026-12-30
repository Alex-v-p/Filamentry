/**
 * The library (boards A1, A2, A4, G1, G41 to G46, G62 to G68, G74, G79): the contents list, the
 * title, the places of the filters and the models in the form that fits the question.
 */
import { NgTemplateOutlet } from '@angular/common';
import {
  Component,
  DestroyRef,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  untracked,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Router, RouterLink } from '@angular/router';

import { QuickUploads } from '../../../core/uploads/quick-uploads';
import { Connection } from '../../../core/shell/connection';
import { PageChrome } from '../../../core/shell/page-chrome';
import { ShellSearch } from '../../../core/shell/shell-search';
import { ShellSearchField } from '../../../core/shell/shell-search-field';
import { Viewport } from '../../../core/shell/viewport';
import {
  LoadContent,
  LoadEmpty,
  LoadSkeleton,
  LoadState,
  Note,
  ProblemBlock,
} from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { ShowMore } from '../../../shared/ui/lists/show-more';
import { SampleMark } from '../../../shared/ui/numbers/sample-mark';
import { MovesFocusOn } from '../../../shared/ui/surface';
import { LibraryAi } from '../../ai/library/library-ai';
import { MeaningResults } from '../../ai/library/meaning-results';
import { LibraryStart } from '../../home/library-start';
import { CollectionEmpty } from '../collections/collection-empty';
import { ContentsList } from '../contents/contents-list';
import { LibraryAddress } from '../data/library-address';
import type { LibraryFilters } from '../data/library-filters';
import { libraryLinks } from '../data/library-links';
import { LibraryStore } from '../data/library-store';
import { FilterBar } from '../filters/filter-bar';
import { modelCount } from '../filters/filter-words';
import { FilterNoMatch } from '../filters/no-match';
import { injectStepFailed } from '../filters/step-failed';
import { FitsSections } from '../fits/fits-sections';
import { OfflineAnswers } from '../fits/offline-answers';
import { GramRows } from '../grams/gram-rows';
import { ModelTable } from '../list/model-table';
import { EmptyList } from '../saved/empty-list';
import { LostFilters } from '../saved/lost-filters';
import { SearchAnswer } from '../search/search-answer';
import { SearchHeading } from '../search/search-heading';
import { SearchResults } from '../search/search-results';
import { LibrarySelection } from '../select/library-selection';
import { SelectionActions } from '../select/selection-actions';
import { FirstUse } from '../states/first-use';
import { ImportProgress } from '../states/import-progress';
import { LibrarySkeleton } from '../states/library-skeleton';
import { ListGone } from '../states/list-gone';
import { NoModelsHere } from '../states/no-models-here';
import type { TileContext } from '../tiles/facts-line';
import { TileGrid } from '../tiles/tile-grid';
import { backToPlace } from './back-to-place';
import { ListActions } from './list-actions';
import { countOfList, listTitle } from './page-titles';

/** A library that didn't load is asked for again by itself (board G63). */
export const RETRY_MS = 10_000;

/** The large first tile needs at least this many models. */
const LARGE_FIRST_FROM = 4;

@Component({
  selector: 'app-library-page',
  imports: [
    CollectionEmpty,
    ContentsList,
    EmptyList,
    FilterBar,
    FilterNoMatch,
    FirstUse,
    FitsSections,
    GramRows,
    Icon,
    ImportProgress,
    LibrarySkeleton,
    LibraryStart,
    ListGone,
    LoadContent,
    LoadEmpty,
    LoadSkeleton,
    LoadState,
    LostFilters,
    MeaningResults,
    ModelTable,
    MovesFocusOn,
    NgTemplateOutlet,
    NoModelsHere,
    Note,
    OfflineAnswers,
    ProblemBlock,
    RouterLink,
    SampleMark,
    SearchHeading,
    SearchResults,
    SelectionActions,
    ShellSearchField,
    ShowMore,
    TileGrid,
  ],
  providers: [LibraryAddress, LibrarySelection, ListActions, SearchAnswer],
  templateUrl: './library-page.html',
  host: { class: 'block' },
})
export class LibraryPage {
  protected readonly address = inject(LibraryAddress);

  protected readonly store = inject(LibraryStore);

  protected readonly selection = inject(LibrarySelection);

  protected readonly viewport = inject(Viewport);

  protected readonly connection = inject(Connection);

  protected readonly listActions = inject(ListActions);

  private readonly shellSearch = inject(ShellSearch);

  private readonly injector = inject(Injector);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  protected readonly searchAnswer = inject(SearchAnswer);

  protected readonly ai = inject(LibraryAi);

  protected readonly links = libraryLinks;

  protected readonly onStepFailed = injectStepFailed(
    this.address,
    () => this.store.list.reload(),
    () => this.saysSearchFailed(),
  );

  protected readonly place = this.address.place;

  protected readonly title = computed(() =>
    listTitle(this.place(), this.store.contents(), this.address.savedSearch()),
  );

  /** How many models the open list has, to say "3 of 4" without the server. */
  protected readonly countOfList = computed(
    () => countOfList(this.place(), this.store.contents()) ?? this.store.totalKept(),
  );

  /** Empty on every other list. */
  protected readonly collectionId = computed(() => {
    const place = this.place();

    return place.kind === 'collection' ? place.id : '';
  });

  protected readonly words = computed(() => this.address.filters().q.trim());

  private readonly isQuestioned = computed(() => !!this.words() || this.address.isNarrowed());

  /** Which form the models take: each of the last three is its own part of the page. */
  protected readonly form = computed<'fits' | 'grams' | 'models'>(() => {
    const filters = this.address.filters();

    if (filters.fits) {
      return 'fits';
    }

    return filters.maxg ? 'grams' : 'models';
  });

  /** "4 models" beside the title; with filters on, the line of filters says how many. */
  protected readonly titleCount = computed(() => {
    const collection = this.listActions.collection();

    return collection && !this.address.isNarrowed() ? modelCount(collection.models) : null;
  });

  /** An address of a collection or saved search that was deleted. */
  protected readonly goneList = computed<'collection' | 'saved search' | null>(() => {
    const place = this.place();
    const contents = this.store.contents();

    if (place.kind === 'collection' && contents) {
      return contents.collections.some((one) => one.id === place.id) ? null : 'collection';
    }

    const searches = this.store.savedSearches.data();

    if (place.kind === 'search' && searches) {
      return searches.some((one) => one.id === place.id) ? null : 'saved search';
    }

    return null;
  });

  /** A library without any model, the archive included; null while unknown. */
  protected readonly isFirstUse = computed(() => {
    const counts = this.store.contents()?.counts;

    if (this.place().kind !== 'all' || this.isQuestioned() || !counts) {
      return false;
    }

    return counts.all_models === 0 && counts.archived === 0;
  });

  protected readonly loadedText = computed(() => {
    const total = this.store.total();

    return total === null ? 'Loaded' : `Loaded, ${total} ${total === 1 ? 'model' : 'models'}`;
  });

  protected readonly showsLargeFirst = computed(() => {
    const { order, reversed } = this.address.order();

    return (
      this.place().kind === 'all' &&
      !this.isQuestioned() &&
      order === 'recent' &&
      !reversed &&
      (this.store.total() ?? 0) >= LARGE_FIRST_FROM
    );
  });

  protected readonly showsList = computed(
    () => this.address.view() === 'list' && !this.viewport.isPhone(),
  );

  protected readonly context = computed<TileContext>(() => {
    if (this.place().kind === 'recent') {
      return 'recent';
    }

    switch (this.address.order().order) {
      case 'last_printed':
        return 'printed';
      case 'added':
        return 'added';
      case 'least_filament':
        return 'grams';
      default:
        return 'normal';
    }
  });

  protected readonly isWholeLibrary = computed(
    () => this.place().kind === 'all' && !this.isQuestioned(),
  );

  /**
   * Search results and the sections of the two filament filters have no place for new models, and
   * on "Recently opened" an old model that was opened elsewhere isn't a new one.
   */
  protected readonly showsImports = computed(
    () => this.place().kind !== 'recent' && !this.words() && this.form() === 'models',
  );

  constructor() {
    // Coalesce bursts of receipts, including Undo. A long transfer refreshes as it goes.
    const uploads = inject(QuickUploads);
    const received = computed(() =>
      uploads
        .drops()
        .map((drop) => [drop.id, drop.saved, drop.write?.result?.undone].join('/'))
        .join(','),
    );
    let previous = received();
    let refresh: ReturnType<typeof setTimeout> | undefined;
    effect(() => {
      const current = received();
      if (current !== previous && !refresh) {
        refresh = setTimeout(() => {
          refresh = undefined;
          this.store.refresh();
        }, 500);
      }
      previous = current;
    });
    inject(DestroyRef).onDestroy(() => clearTimeout(refresh));

    inject(PageChrome).describe(() =>
      this.place().kind === 'all'
        ? {}
        : { title: this.title(), smallTitle: true, ...this.listActions.phoneBar() },
    );
    backToPlace();
    this.readAgain();
    this.followSearchField();
    this.retryWhileFailed();
  }

  /** The results show their own block when the rows still answer other words. */
  private saysSearchFailed(): boolean {
    const answered = this.store.answeredWords();

    return (
      !!this.words() && !this.store.isOffline() && answered !== null && answered !== this.words()
    );
  }

  protected removeFilter(changes: Partial<LibraryFilters>): void {
    void this.address.set(changes);
  }

  protected showMore(): void {
    if (this.store.moreFailed()) {
      this.store.list.reload();
      return;
    }

    const shownBefore = this.store.models().length;
    const focusNewOne = effect(
      () => {
        const added = this.store.models()[shownBefore];

        if (added) {
          untracked(() => {
            focusNewOne.destroy();
            this.focusModel(added.id);
          });
        }
      },
      { injector: this.injector },
    );

    void this.address.showMore();
  }

  private focusModel(modelId: string): void {
    afterNextRender(
      () => {
        const link = this.element.querySelector<HTMLElement>(`[data-model-link="${modelId}"]`);

        // "Show 24 more" keeps the scroll position (D1).
        link?.focus({ preventScroll: true });
      },
      { injector: this.injector },
    );
  }

  /** By Back the list is as it was left; another way here is a fresh visit. */
  private readAgain(): void {
    if (inject(Router).currentNavigation()?.trigger === 'popstate') {
      this.store.refreshIfOld();
      return;
    }

    this.store.startVisit();
    this.store.refreshContents();
  }

  /**
   * The words of the address and those of the search field are the same text. Enter opens "All
   * models", so only that list takes a search.
   */
  private followSearchField(): void {
    // Only the words: another change of the address must not wipe what is being typed.
    const addressWords = computed(() => this.address.filters().q);

    effect(() => {
      const words = addressWords();

      untracked(() => this.shellSearch.setText(words));
    });

    if (this.place().kind === 'all') {
      this.shellSearch.submitted
        .pipe(takeUntilDestroyed())
        .subscribe((text) => void this.address.set({ q: text.trim() }));
    }

    this.shellSearch.cleared.pipe(takeUntilDestroyed()).subscribe(() => {
      if (this.words() || this.address.questionRunId()) {
        void this.address.set({ q: '' });
      }
    });
  }

  private retryWhileFailed(): void {
    effect((onCleanup) => {
      // Also behind the copy on this device: one failed request shows it without being offline.
      if (!this.store.list.problem() || this.connection.isOffline()) {
        return;
      }

      const timer = setTimeout(() => this.store.list.reload(), RETRY_MS);

      onCleanup(() => clearTimeout(timer));
    });
  }
}
