/** "Save this search" and the menu of a saved search: board G52. */
import { Injectable, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { catchError, map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { Connection } from '../../../core/shell/connection';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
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

  /** The page's question while it changed the filters of its saved search, else null. */
  private readonly changedQuestion = signal<LibraryQuestion | null>(null);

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

    const isOnItsPage = this.router.url.split('?')[0] === libraryLinks.savedSearch(searchId);
    const changed = isOnItsPage ? this.changedQuestion() : null;
    const offline = this.connection.isOffline() ? 'Needs a connection' : undefined;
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
        unavailable: offline ?? (changed ? undefined : 'Nothing is changed'),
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
    this.changes.run({
      doing: `saving your changes to ${search.name}`,
      notDone: 'Your changes aren’t saved.',
      send: (idempotencyKey) =>
        this.api
          .put('/api/v1/library/saved-searches/{search_id}', {
            path: { search_id: search.id },
            body: {
              name: search.name,
              version: search.version,
              filters: savedFiltersOf(question),
            },
            idempotencyKey,
          })
          // The saved search now is what the page shows, so the address needs no filters.
          .pipe(
            map((change) => {
              void this.router.navigateByUrl(libraryLinks.savedSearch(search.id));

              return change;
            }),
          ),
      text: () => 'Search saved',
    });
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
              if (this.router.url.split('?')[0] === libraryLinks.savedSearch(search.id)) {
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
