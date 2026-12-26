/**
 * The models on screen and what stands around them. It lives longer than the page, so that Back
 * from a model shows the same list in the same order at once; the list is read again on return
 * only when it is older than a minute, and never while someone looks at it.
 */
import { DOCUMENT } from '@angular/common';
import { Injectable, computed, effect, inject, signal, untracked } from '@angular/core';
import { Observable, map, of, switchMap, tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { DeviceCopy } from './device-copy';
import { DeviceFigures } from './device-figures';
import { CatalogueQuery, LibraryQuestion, catalogueQuery } from './library-query';
import {
  AskedRows,
  ListRows,
  awaitingQuestion,
  mergeRows,
  placeKey,
  rowsToAsk,
  withoutOtherLists,
} from './library-rows';
import { loadList } from './load-list';
import {
  CatalogueContents,
  CatalogueList,
  LibraryPlace,
  MODELS_AT_ONCE,
  ModelSummary,
  SavedSearch,
  SearchOutcome,
} from './library-types';
import { OfflineView, offlineView } from './offline-view';

export const REFRESH_AFTER_MS = 60_000;

/** Where someone was when they left the list, so that Back puts them there. */
export interface LeftAt {
  url: string;

  scrollY: number;

  modelId: string | null;
}

interface Wanted {
  place: LibraryPlace;

  /** Null while the saved search of the page isn't known yet. */
  question: LibraryQuestion | null;

  shown: number;

  visit: number;
}

type ItemsChange = (items: ModelSummary[]) => ModelSummary[];

/** The total moves with the models that the change takes off or puts back. */
function withChange<List extends CatalogueList>(list: List, change: ItemsChange): List {
  const items = change(list.items);

  return { ...list, items, total: list.total + items.length - list.items.length };
}

@Injectable({ providedIn: 'root' })
export class LibraryStore {
  private readonly api = inject(ApiClient);

  private readonly connection = inject(Connection);

  private readonly deviceCopy = inject(DeviceCopy);

  private readonly figures = inject(DeviceFigures);

  private readonly document = inject(DOCUMENT);

  private readonly wanted = signal<Wanted | null>(null);

  /** Changes of the items made while the list is on its way: its answer may be older. */
  private changesSinceAsked: ItemsChange[] = [];

  private visit = 0;

  private startsVisit = false;

  /** The next answer follows a change of the owner, see `mergeRows`. */
  private isOwnChange = false;

  /** Set once a library page opened, so that nothing is read before. */
  private readonly isOpen = signal(false);

  // Keyed by what the server is asked, so that another view or the same order asks nothing.
  private readonly rows = createResource<AskedRows, ListRows>({
    params: () => {
      const wanted = this.wanted();

      if (!wanted?.question) {
        return undefined;
      }

      const { place, question, shown, visit } = wanted;

      return { query: catalogueQuery(question), shown, place: placeKey(place), visit };
    },
    load: (asked) => this.loadRows(asked),
    isEmpty: (list) => list.total === 0,
    keepPrevious: true,
  });

  /** "Show 24 more" failed; the rows that were there stay. */
  readonly moreFailed = computed(() => {
    const rows = this.list.data();

    return (
      this.list.refreshFailed() && !!rows && rows.shown < (this.wanted()?.shown ?? MODELS_AT_ONCE)
    );
  });

  /** A folder import that was seen on this visit: its models wait behind "Show them". */
  readonly imports = signal<'none' | 'running' | 'ended'>('none');

  private readonly contentsResource = createResource({
    params: () => (this.isOpen() ? 'contents' : undefined),
    load: () => this.api.get('/api/v1/catalogue/contents'),
  });

  readonly savedSearches = createResource<string, SavedSearch[]>({
    params: () => (this.isOpen() ? 'saved-searches' : undefined),
    load: () => this.api.get('/api/v1/library/saved-searches'),
  });

  /** The saved searches of the server, else, without it, those kept on this device. */
  readonly searches = computed<SavedSearch[] | undefined>(() => {
    const fromServer = this.savedSearches.data();

    if (fromServer) {
      return fromServer;
    }

    const isUnreachable =
      this.connection.isOffline() || this.savedSearches.problem()?.isConnectionProblem === true;

    return isUnreachable ? this.deviceCopy.library()?.searches : undefined;
  });

  private readonly tags = createResource({
    params: () => (this.isOpen() ? 'tags' : undefined),
    load: () => this.api.get('/api/v1/library/tags'),
  });

  /** The rows of the open list. A saved search that didn't load counts as a list that didn't. */
  readonly list = awaitingQuestion(
    withoutOtherLists(
      this.rows,
      computed(() => {
        const rows = this.rows.data();
        const wanted = this.wanted();

        return !!rows && !!wanted && rows.place !== placeKey(wanted.place);
      }),
    ),
    computed(() => this.wanted()?.question === null),
    this.savedSearches,
  );

  /** What fails or is busy with the contents list alone. */
  readonly contentsList = this.contentsResource;

  /** The server can't be reached, so the library comes from this device. */
  readonly isOffline = computed(
    () => this.connection.isOffline() || this.list.problem()?.isConnectionProblem === true,
  );

  /** The open list from the copy on this device; null while nothing can be said of it. */
  readonly offlineView = computed<OfflineView | null>(() => {
    const question = this.wanted()?.question;
    const copy = this.deviceCopy.library();

    return question && copy ? offlineView(copy, question) : null;
  });

  /** Offline, with a filter or a saved search that only the server can answer. */
  readonly needsConnection = computed(() => {
    const wanted = this.wanted();

    if (!this.isOffline() || !wanted) {
      return false;
    }

    return !wanted.question || !!this.offlineView()?.missing;
  });

  /** The models on screen, in their order. */
  readonly models = computed<ModelSummary[]>(() => {
    if (this.isOffline()) {
      const matches = this.offlineView()?.models ?? [];

      return matches.slice(0, this.wanted()?.shown ?? MODELS_AT_ONCE);
    }

    return this.list.data()?.items ?? [];
  });

  /** Null while unknown, never 0. */
  readonly total = computed<number | null>(() => {
    if (this.needsConnection()) {
      return null;
    }

    if (this.isOffline()) {
      const view = this.offlineView();

      // With nothing kept on this device, nothing is known.
      return view && this.totalKept() > 0 ? view.models.length : null;
    }

    return this.list.data()?.total ?? null;
  });

  /**
   * The words that the rows of the list answer. Read from the rows themselves: when the words
   * change, the list isn't busy yet and still holds the answer to the words before.
   */
  readonly answeredWords = computed(() => {
    const question = this.list.data()?.question;

    return question ? (JSON.parse(question) as CatalogueQuery).text : null;
  });

  readonly search = computed<SearchOutcome | null>(() =>
    this.isOffline() ? null : (this.list.data()?.search ?? null),
  );

  readonly contents = computed<CatalogueContents | null>(() => {
    const fromServer = this.contentsResource.data();

    return (this.isOffline() ? this.deviceCopy.library()?.contents : fromServer) ?? null;
  });

  /** How many models the library has, to say "24 of 312" without the server. */
  readonly totalKept = computed(() => this.deviceCopy.library()?.models.length ?? 0);

  private readonly tagNames = computed<Record<string, string>>(() =>
    Object.fromEntries((this.tags.data()?.tags ?? []).map((tag) => [tag.id, tag.name])),
  );

  leftAt: LeftAt | null = null;

  constructor() {
    // Every answer goes into the copy on this device.
    effect(() => {
      const list = this.list.data();
      const contents = this.contentsResource.data() ?? null;
      const tags = this.tagNames();

      if (list) {
        untracked(() => void this.deviceCopy.remember(list.items, contents, tags));
      }
    });

    effect(() => {
      const searches = this.savedSearches.data();

      // Also when the list arrives first: without a copy yet there is nothing to add them to.
      if (searches && this.list.data()) {
        untracked(() => this.deviceCopy.rememberSearches(searches));
      }
    });

    effect(() => {
      if (this.connection.restored() > 0) {
        untracked(() => {
          this.refreshQuietly();
          this.figures.read();
        });
      }
    });

    this.document.addEventListener('visibilitychange', () => {
      if (this.document.visibilityState === 'visible') {
        this.refreshIfOld();
      }
    });
  }

  /** A saved search needs the reads below before it can say what to ask for. */
  open(): void {
    this.isOpen.set(true);
  }

  /** The Library was opened anew, not by Back: what was opened since moves to its place. */
  startVisit(): void {
    this.startsVisit = true;
    this.figures.read();
  }

  show(question: LibraryQuestion, shown: number): void {
    this.want(question.place, question, shown);
  }

  /** A page whose saved search isn't known yet: the rows of the earlier list go at once. */
  awaitSavedSearch(place: LibraryPlace, shown: number): void {
    this.want(place, null, shown);
  }

  private want(place: LibraryPlace, question: LibraryQuestion | null, shown: number): void {
    if (this.startsVisit) {
      this.startsVisit = false;
      this.visit++;
      this.imports.set('none');
    }

    this.wanted.set({ place, question, shown, visit: this.visit });
  }

  /** After a change of the owner: the list and every number. */
  refresh(): void {
    this.isOwnChange = true;
    this.refreshQuietly();
    this.figures.read();
  }

  refreshContents(): void {
    this.contentsResource.reload();
    this.savedSearches.reload();
    this.tags.reload();
  }

  /** On coming back to the tab or to the Library from another page. */
  refreshIfOld(): void {
    const updatedAt = this.list.updatedAt();

    if (updatedAt !== null && Date.now() - updatedAt > REFRESH_AFTER_MS) {
      this.refreshQuietly();
    }
  }

  /** Changes what a tile shows at once, such as its star. */
  patch(modelId: string, changes: Partial<ModelSummary>): void {
    this.changeItems((items) =>
      items.map((item) => (item.id === modelId ? { ...item, ...changes } : item)),
    );
  }

  /**
   * Takes a model off the list at once, such as one that was archived. The result puts it back in
   * its place, for Undo; when another list is open by then, that list is read again instead.
   */
  remove(modelId: string): () => void {
    const list = this.list.data();
    const index = list?.items.findIndex((item) => item.id === modelId) ?? -1;
    const removed = list?.items[index];

    if (!list || !removed) {
      return () => undefined;
    }

    this.changeItems((all) => all.filter((item) => item.id !== modelId));

    return () => {
      const current = this.list.data();

      if (current?.place !== list.place || current.question !== list.question) {
        this.refresh();
        return;
      }

      if (!current.items.some((item) => item.id === modelId)) {
        this.changeItems((all) =>
          all.some((item) => item.id === modelId)
            ? all
            : [...all.slice(0, index), removed, ...all.slice(index)],
        );
      }
    };
  }

  /**
   * "Show them": the newest models on top, until the next visit. Emits the first one put on top,
   * or null when the list started again instead.
   */
  showNewest(count: number): Observable<string | null> {
    const wanted = this.wanted();
    const asked = this.list.data();

    if (!wanted?.question || !asked) {
      return of(null);
    }

    const query = catalogueQuery(wanted.question);
    // A list that shows all it has can ask for everything, and so also finds an older model that
    // joined it, such as one that was added to the open collection.
    const isWholeList = asked.items.length >= asked.total;
    const newestFirst = { ...query, sort: 'added' as const, reverse: false };

    return loadList(this.api, newestFirst, isWholeList ? asked.total + count : count).pipe(
      switchMap((newest) => {
        const known = new Set(asked.items.map((item) => item.id));
        // On a list that is only partly shown, a row that isn't on screen may be an old one of
        // the list. Only a model added after the list was read is surely new to it.
        const fresh = newest.items.filter(
          (item) => !known.has(item.id) && (isWholeList || Date.parse(item.added_at) > asked.since),
        );

        if (fresh.length < count) {
          return this.startAgain(asked, query);
        }

        this.changeRowsOf(asked, (rows) => {
          const listed = new Set(rows.items.map((item) => item.id));
          const onTop = fresh.filter((item) => !listed.has(item.id));

          return { ...rows, items: [...onTop, ...rows.items], total: newest.total, waiting: 0 };
        });

        return of(fresh[0].id);
      }),
      tap(() => this.refreshContents()),
    );
  }

  /** The waiting models may be old ones, so the server's order says where they are. */
  private startAgain(asked: ListRows, query: CatalogueQuery): Observable<null> {
    return loadList(this.api, query, asked.shown).pipe(
      map((answer) => {
        this.changeRowsOf(asked, (rows) => ({
          ...rows,
          ...answer,
          waiting: 0,
          since: Date.now(),
        }));

        return null;
      }),
    );
  }

  /** Only onto the rows of the list that was asked about: another one may be open by now. */
  private changeRowsOf(asked: ListRows, change: (rows: ListRows) => ListRows): void {
    const list = this.list.data();

    if (list && list.place === asked.place && list.question === asked.question) {
      this.rows.change(change);
    }
  }

  private refreshQuietly(): void {
    this.list.reload();
    this.refreshContents();
  }

  private changeItems(change: ItemsChange): void {
    if (this.rows.busy()) {
      this.changesSinceAsked.push(change);
    }

    if (this.list.data()) {
      this.rows.change((rows) => withChange(rows, change));
    }
  }

  private loadRows(asked: AskedRows): Observable<ListRows> {
    // The server has every earlier change when it gets this request.
    this.changesSinceAsked = [];

    return loadList(this.api, asked.query, rowsToAsk(this.rows.data(), asked)).pipe(
      map((answer) => {
        const current = this.changesSinceAsked.reduce(withChange, answer);

        // Read on arrival, so that a star set while waiting stays in its place.
        const rows = mergeRows(this.rows.data(), asked, current, this.isOwnChange);

        this.isOwnChange = false;

        return rows;
      }),
    );
  }
}
