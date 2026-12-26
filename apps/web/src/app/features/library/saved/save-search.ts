/** "Save this search" and the menu of a saved search: board G52. */
import { Injectable, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { catchError, map, of, throwError } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { SessionCache } from '../../../core/data/session-cache';
import { SaveActions } from '../../../core/saves/save-actions';
import { isStale } from '../../../core/saves/save-rules';
import { Connection } from '../../../core/shell/connection';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { libraryLinks } from '../data/library-links';
import type { LibraryQuestion } from '../data/library-query';
import { LibraryStore } from '../data/library-store';
import type { SavedSearch } from '../data/library-types';
import { Change, LibraryChanges } from '../tags/library-changes';
import { openNameDialog } from '../tags/name-dialog';
import type { Existing } from '../tags/name-form';
import { proposedName } from './proposed-name';
import { SavedFiltersInput, savedFiltersOf } from './saved-filters';

@Injectable({ providedIn: 'root' })
export class SaveSearch {
  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly store = inject(LibraryStore);

  private readonly changes = inject(LibraryChanges);

  private readonly router = inject(Router);

  private readonly connection = inject(Connection);

  private readonly saves = inject(SaveActions);

  private readonly toasts = inject(Toasts);

  /** The saved searches that a save is on its way for. */
  private readonly inFlight = signal<ReadonlySet<string>>(new Set());

  /** The page's question while it changed the filters of its saved search, else null. */
  private readonly changedQuestion = signal<LibraryQuestion | null>(null);

  constructor() {
    // Signing out drops a running save without an answer, so nothing else would take it away.
    inject(SessionCache).register(() => this.inFlight.set(new Set()));
  }

  isSaving(searchId: string): boolean {
    return this.inFlight().has(searchId);
  }

  private setSaving(searchId: string, isSaving: boolean): void {
    this.inFlight.update((ids) => {
      const next = new Set(ids);

      if (isSaving) {
        next.add(searchId);
      } else {
        next.delete(searchId);
      }

      return next;
    });
  }

  followChanges(question: LibraryQuestion | null): void {
    this.changedQuestion.set(question);
  }

  /** The names of the chosen tags are part of the proposed name; without them it is shorter. */
  save(question: LibraryQuestion, origin: HTMLElement): void {
    const collections = new Map(
      (this.store.contents()?.collections ?? []).map((one) => [one.id, one.name] as const),
    );
    const tagNames = question.filters.tag.length
      ? this.api.get('/api/v1/library/tags').pipe(
          map((overview) => overview.tags.map((tag) => [tag.id, tag.name] as const)),
          catchError(() => of([])),
        )
      : of([]);

    tagNames.subscribe((tags) => {
      const names = { tags: new Map(tags), collections };

      this.openSave(savedFiltersOf(question), proposedName(question, names), origin);
    });
  }

  private openSave(filters: SavedFiltersInput, initial: string, origin?: HTMLElement): void {
    openNameDialog(
      this.surfaces,
      'Save this search',
      {
        id: 'library-save-search',
        initial,
        version: null,
        what: 'The search',
        button: 'Save',
        busyText: 'Saving',
        lead: 'Saves the words, filters and sort order. It shows new models that match later too.',
        unsaved: () => 'This search isn’t saved yet.',
        send: (name, idempotencyKey) =>
          this.api.post('/api/v1/library/saved-searches', {
            body: { name, filters },
            idempotencyKey,
          }),
        takenText: () => 'You already saved a search with this name.',
        taken: {
          isMain: false,
          label: () => 'Replace the old one',
          run: (existing) => this.replace(existing, filters),
        },
        saved: (change) => this.reportNew(change),
        reopen: () => this.openSave(filters, initial),
      },
      origin,
    );
  }

  /** "…" on a saved search, in the contents list and beside its title. */
  openMenu(searchId: string, origin: HTMLElement): void {
    const search = this.store.savedSearches.data()?.find((one) => one.id === searchId);

    if (!search) {
      return;
    }

    const changed = this.isOnPageOf(searchId) ? this.changedQuestion() : null;
    const offline = this.connection.isOffline() ? 'Needs a connection' : undefined;
    const saving = this.isSaving(searchId) ? 'Saving' : undefined;
    const unchanged = changed ? undefined : 'Nothing is changed';
    const entries: MenuEntry[] = [
      {
        text: 'Rename',
        icon: 'edit',
        unavailable: offline,
        run: () => this.rename(search, origin),
      },
      {
        text: 'Save my changes',
        hint: 'Uses the filters you see now',
        icon: 'check',
        unavailable: offline ?? saving ?? unchanged,
        run: () => changed && this.saveChanges(search, changed),
      },
      'separator',
      {
        text: 'Delete saved search',
        hint: 'The models stay',
        icon: 'x',
        danger: true,
        unavailable: offline,
        run: () => this.delete(search),
      },
    ];

    openMenu(this.surfaces, { title: `More for ${search.name}`, origin, entries, width: 290 });
  }

  /** "Save changes": the saved search takes the filters of the page. */
  saveChanges(search: SavedSearch, question: LibraryQuestion): void {
    this.storeFilters(search, savedFiltersOf(question), {
      doing: `saving your changes to ${search.name}`,
      notDone: 'Your changes aren’t saved.',
      // The saved search now is what the page shows, so the address needs no filters.
      saved: () => void this.router.navigateByUrl(libraryLinks.savedSearch(search.id)),
    });
  }

  /**
   * The answer can come long after the click, when the owner is somewhere else or has picked other
   * filters. Then the app stays where it is.
   */
  private isStillShown(searchId: string, filters: SavedFiltersInput): boolean {
    const question = this.changedQuestion();

    return (
      this.isOnPageOf(searchId) &&
      !!question &&
      JSON.stringify(savedFiltersOf(question)) === JSON.stringify(filters)
    );
  }

  /** "Save without it": the saved search drops the deleted tag or collection, and nothing else. */
  saveWithoutLost(search: SavedSearch): void {
    const lost = new Set(search.lost_filters.map((one) => one.id));
    const filters = {
      ...search.filters,
      tag_ids: search.filters.tag_ids.filter((id) => !lost.has(id)),
      collection_ids: search.filters.collection_ids.filter((id) => !lost.has(id)),
    } as SavedFiltersInput;

    this.storeFilters(search, filters, {
      doing: `saving the search ${search.name}`,
      notDone: 'The search isn’t saved.',
    });
  }

  private storeFilters(
    search: SavedSearch,
    filters: SavedFiltersInput,
    { doing, notDone, saved }: { doing: string; notDone: string; saved?: () => void },
  ): void {
    // A second click would send the same version again, which reads as "another device".
    if (this.isSaving(search.id)) {
      return;
    }

    void this.saves.run<Change | ApiProblem>({
      doing,
      notDone,
      send: (idempotencyKey) => {
        this.setSaving(search.id, true);

        return (
          this.api
            .put('/api/v1/library/saved-searches/{search_id}', {
              path: { search_id: search.id },
              body: { name: search.name, version: search.version, filters },
              idempotencyKey,
            })
            // Sending the same version again can't work, so this isn't the usual "Try again".
            .pipe(
              catchError((error) => {
                const problem = ApiProblem.from(error);

                return isStale(problem) ? of(problem) : throwError(() => error);
              }),
            )
        );
      },
      readStored: (result) => of(result as unknown as Change),
      refused: () => this.setSaving(search.id, false),
      done: (answer) => {
        this.setSaving(search.id, false);

        if (answer instanceof ApiProblem) {
          this.toasts.error('Changed on another device', {
            action: { label: 'Show newest', run: () => this.showNewest(search.id) },
          });
          return;
        }

        if (this.isStillShown(search.id, filters)) {
          saved?.();
        }

        if (answer) {
          this.changes.report(answer, { text: () => 'Search saved' });
        } else {
          this.changes.changed();
        }
      },
    });
  }

  /** The saved search as it is now; on its page the changes that weren't saved are dropped. */
  private showNewest(searchId: string): void {
    this.store.refreshContents();

    if (this.isOnPageOf(searchId)) {
      void this.router.navigateByUrl(libraryLinks.savedSearch(searchId));
    }
  }

  private isOnPageOf(searchId: string): boolean {
    return this.router.url.split('?')[0] === libraryLinks.savedSearch(searchId);
  }

  private rename(search: SavedSearch, origin?: HTMLElement): void {
    // A rename replaces the whole search, so the filters have to be those of the version it sends.
    // "Open again" keeps that version, so it starts from the newest search that was read.
    let latest = search;
    let filters = search.filters as SavedFiltersInput;

    openNameDialog(
      this.surfaces,
      'Rename saved search',
      {
        id: `library-rename-search-${search.id}`,
        initial: search.name,
        version: search.version,
        what: 'The new name',
        button: 'Rename',
        busyText: 'Saving',
        unsaved: () => 'The new name isn’t saved.',
        send: (name, idempotencyKey, version) =>
          this.api.put('/api/v1/library/saved-searches/{search_id}', {
            path: { search_id: search.id },
            body: { name, version: version!, filters },
            idempotencyKey,
          }),
        readCurrent: () =>
          this.readStored(search.id).pipe(
            map((stored) => {
              latest = stored;
              filters = stored.filters as SavedFiltersInput;

              return { values: { name: stored.name }, version: stored.version, changedAt: null };
            }),
          ),
        takenText: () => 'You already saved a search with this name.',
        saved: (change) => this.changes.report(change, { text: () => 'Search saved' }),
        reopen: () => this.rename(latest),
      },
      origin,
    );
  }

  private replace(existing: Existing, filters: SavedFiltersInput): void {
    this.changes.run({
      doing: `replacing the search ${existing.name}`,
      notDone: 'The search isn’t saved.',
      send: (idempotencyKey) =>
        this.api.put('/api/v1/library/saved-searches/{search_id}', {
          path: { search_id: existing.id },
          body: { name: existing.name, version: existing.version, filters },
          idempotencyKey,
        }),
      text: () => 'Search saved',
    });
  }

  private reportNew(change: Change): void {
    this.changes.report(change, {
      text: () => 'Search saved',
      action: {
        label: 'Open',
        run: () => void this.router.navigateByUrl(libraryLinks.savedSearch(change.id)),
      },
    });
  }

  private delete(search: SavedSearch): void {
    this.changes.run({
      doing: `deleting the saved search ${search.name}`,
      notDone: 'The saved search isn’t deleted.',
      send: (idempotencyKey) =>
        this.api
          .delete('/api/v1/library/saved-searches/{search_id}', {
            path: { search_id: search.id },
            idempotencyKey,
          })
          .pipe(
            map((change) => {
              if (this.isOnPageOf(search.id)) {
                void this.router.navigateByUrl(libraryLinks.allModels);
              }

              return change;
            }),
          ),
      text: () => 'Saved search deleted',
    });
  }

  private readStored(searchId: string) {
    return this.api
      .get('/api/v1/library/saved-searches')
      .pipe(map((all) => all.find((one) => one.id === searchId)!));
  }
}
