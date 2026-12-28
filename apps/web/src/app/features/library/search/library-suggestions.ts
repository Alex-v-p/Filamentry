/** What the search field of every page lists and where a search leads (D1, "Search"). */
import { Injectable, computed, inject, signal } from '@angular/core';
import { Router, UrlTree } from '@angular/router';
import { Subscription, catchError, concatMap, from, last, of, switchMap, timer } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { randomId } from '../../../core/api/random-id';
import { SessionCache } from '../../../core/data/session-cache';
import { SaveActions } from '../../../core/saves/save-actions';
import type { SearchList, SearchSuggestionSource } from '../../../core/shell/search-suggestions';
import { LibraryAi } from '../../ai/library/library-ai';
import { libraryLinks } from '../data/library-links';
import { filtersFromSaved } from '../data/library-query';
import { LibraryStore } from '../data/library-store';
import { SearchOpenings } from './search-openings';
import {
  CatalogueSuggestions,
  SuggestionActions,
  emptyFieldList,
  typedList,
} from './suggestion-rows';

type Schemas = components['schemas'];

/** After the last key (docs/design/D0.md). */
export const SUGGEST_AFTER_MS = 250;

interface Answer {
  words: string;

  found: CatalogueSuggestions | 'failed';
}

/** A list of the library, whose filters stay on when a search starts from it. */
const LIBRARY_LIST = /^\/(favourites|recent|collections\/[^/]+|searches\/[^/]+)$/;

/** Names of the address that belong to the list left behind, not to its filters. */
const LEFT_BEHIND = ['q', 'shown', 'changed', 'was', 'exact', 'question'];

@Injectable({ providedIn: 'root' })
export class LibrarySuggestions implements SearchSuggestionSource {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly saves = inject(SaveActions);

  private readonly openings = inject(SearchOpenings);

  private readonly ai = inject(LibraryAi);

  private readonly words = signal('');

  private readonly answer = signal<Answer | null>(null);

  private readonly recent = signal<Schemas['RecentSearch'][] | null>(null);

  private readonly saved = signal<Schemas['SavedSearchCount'][] | null>(null);

  /** Holds the saved searches that the open library page has read. */
  private readonly library = inject(LibraryStore);

  private asking: Subscription | null = null;

  private readonly actions: SuggestionActions = {
    openModel: (model) => {
      this.openings.chose(model.model_id, this.words());

      // A part has no page of its own: the model page shows the parts.
      void this.router.navigateByUrl(libraryLinks.model(model.model_id));
    },
    openTag: (tagId) => void this.router.navigate(['/'], { queryParams: { tag: tagId } }),
    openCollection: (id) => void this.router.navigateByUrl(libraryLinks.collection(id)),
    openSavedSearch: (id) => void this.router.navigateByUrl(libraryLinks.savedSearch(id)),
    clearRecent: () => this.clearRecent(),
  };

  readonly list = computed<SearchList>(() => {
    const words = this.words();

    if (!words) {
      const recent = this.recent();
      const saved = this.saved();

      return emptyFieldList(
        { recent: recent ?? [], saved: saved ?? [], isKnown: recent !== null && saved !== null },
        this.actions,
        this.ai.examples(),
      );
    }

    const answer = this.answer();
    const isCurrent = answer?.words === words;

    // A failure of earlier words says nothing about these.
    const found = answer && (isCurrent || answer.found !== 'failed') ? answer.found : null;

    return typedList(words, found, isCurrent, this.actions, this.ai.about(words));
  });

  constructor() {
    inject(SessionCache).register(() => {
      this.asking?.unsubscribe();
      this.words.set('');
      this.answer.set(null);
      this.recent.set(null);
      this.saved.set(null);
    });
  }

  opened(words: string): void {
    this.readRecent();

    this.api
      .get('/api/v1/catalogue/contents')
      .pipe(catchError(() => of(null)))
      .subscribe((contents) => this.saved.set(contents?.saved_searches ?? null));

    this.typed(words);
  }

  /** Asks 250 ms after the last key; an older question is dropped, so it can't answer late. */
  typed(words: string): void {
    const asked = words.trim();

    this.words.set(asked);
    this.asking?.unsubscribe();

    if (!asked) {
      this.ai.readExamples();
      this.answer.set(null);
      return;
    }

    this.asking = timer(SUGGEST_AFTER_MS)
      .pipe(
        switchMap(() => this.api.get('/api/v1/catalogue/suggestions', { query: { text: asked } })),
        catchError(() => of('failed' as const)),
      )
      .subscribe((found) => this.answer.set({ words: asked, found }));
  }

  searched(words: string): void {
    this.openings.searched(words);
  }

  /** Always "All models", with the filters that were on; Favourites becomes a filter. */
  resultsUrl(currentUrl: string, words: string): UrlTree | null {
    const path = currentUrl.split('?')[0];

    if (!words && !LIBRARY_LIST.test(path)) {
      return null;
    }

    const kept = this.keptFrom(currentUrl);

    // A search orders by best match, not by the order of the list it started from.
    delete kept['sort'];

    return this.allModels(words ? { ...kept, q: words } : kept);
  }

  /** "All models" without words, with the filters and the order of the list. */
  clearedUrl(currentUrl: string): UrlTree | null {
    const isList = LIBRARY_LIST.test(currentUrl.split('?')[0]);

    return isList ? this.allModels(this.keptFrom(currentUrl)) : null;
  }

  private allModels(queryParams: Record<string, unknown>): UrlTree {
    return this.router.createUrlTree(['/'], { queryParams });
  }

  /** What of the address of a list goes along to "All models"; nothing from other pages. */
  private keptFrom(currentUrl: string): Record<string, unknown> {
    const path = currentUrl.split('?')[0];

    if (!LIBRARY_LIST.test(path)) {
      return {};
    }

    const kept = { ...this.filtersOn(path, this.router.parseUrl(currentUrl).queryParams) };

    for (const name of LEFT_BEHIND) {
      delete kept[name];
    }

    if (path === libraryLinks.favourites) {
      kept['fav'] = '1';
    }

    return kept;
  }

  /** An unchanged saved search keeps its filters out of the address. */
  private filtersOn(path: string, params: Record<string, unknown>): Record<string, unknown> {
    const saved = this.library.savedSearches
      .data()
      ?.find((one) => libraryLinks.savedSearch(one.id) === path);

    if (!saved || params['changed']) {
      return params;
    }

    const filters = Object.entries(filtersFromSaved(saved.filters))
      .filter(([, value]) => (Array.isArray(value) ? value.length > 0 : value))
      .map(([name, value]) => [name, value === true ? '1' : value]);

    return Object.fromEntries(filters);
  }

  private readRecent(): void {
    this.api
      .get('/api/v1/library/recent-searches')
      // Unknown, so no examples claim that nothing was ever searched.
      .pipe(catchError(() => of(null)))
      .subscribe((recent) => this.recent.set(recent));
  }

  private clearRecent(): void {
    const cleared = this.recent() ?? [];

    void this.saves.run({
      doing: 'clearing the recent searches',
      notDone: 'The recent searches aren’t cleared.',
      send: (idempotencyKey) =>
        this.api.delete('/api/v1/library/recent-searches', { idempotencyKey }),
      done: () => {
        this.recent.set([]);

        return {
          text: 'Recent searches cleared',
          undo: {
            doing: 'putting the recent searches back',
            notDone: 'Couldn’t undo this.',
            // Oldest first: each one that is recorded again moves to the front.
            send: () =>
              from([...cleared].reverse()).pipe(
                concatMap((search) =>
                  this.api.post('/api/v1/library/recent-searches', {
                    body: { text: search.text },
                    idempotencyKey: randomId(),
                  }),
                ),
                last(null, null),
              ),
            done: () => this.readRecent(),
          },
        };
      },
    });
  }
}
