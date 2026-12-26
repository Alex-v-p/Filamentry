/**
 * One answer of the catalogue about the list on screen. It is asked again for another question,
 * when the list was read again or got other models or stars, after every change of the owner,
 * also to a model that the list doesn't have, such as the 30th row of "Filament needed", and when
 * the server answers again. The answer of another list is never shown.
 */
import { Signal, computed, effect, inject, signal, untracked } from '@angular/core';
import { Observable, tap } from 'rxjs';

import { Resource, createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { CatalogueQuery, LibraryQuestion, catalogueQuery } from '../data/library-query';
import { placeKey, withoutOtherLists } from '../data/library-rows';
import { LibraryStore } from '../data/library-store';

export interface CatalogueAnswer<Answer> extends Resource<Answer> {
  /** The query that the data answers, as JSON; null before the first answer. */
  loadedFor: Signal<string | null>;
}

/** Call in an injection context. A null question asks nothing. */
export function createCatalogueAnswer<Answer>(
  question: Signal<LibraryQuestion | null>,
  store: LibraryStore,
  load: (query: CatalogueQuery) => Observable<Answer>,
): CatalogueAnswer<Answer> {
  const loadedFor = signal<string | null>(null);

  const loadedPlace = signal<string | null>(null);

  const askedPlace = computed(() => {
    const asked = question();

    return asked ? placeKey(asked.place) : null;
  });

  // The place is part of what is asked: two lists can ask the same query.
  const resource = createResource<{ query: CatalogueQuery; place: string }, Answer>({
    params: () => {
      const asked = question();

      return asked ? { query: catalogueQuery(asked), place: placeKey(asked.place) } : undefined;
    },
    load: ({ query, place }) =>
      load(query).pipe(
        tap(() => {
          loadedFor.set(JSON.stringify(query));
          loadedPlace.set(place);
        }),
      ),
    keepPrevious: true,
  });

  const answer = withoutOtherLists(
    resource,
    computed(() => askedPlace() !== null && loadedPlace() !== askedPlace()),
  );

  const listed = computed(() => {
    const rows = store.list.data();

    return (
      rows && {
        // "Show 24 more" reads the list again too, and changes nothing here.
        asked: `${rows.question} ${rows.shown}`,
        state: [
          store.list.updatedAt(),
          ...rows.items.map((item) => item.id + item.favourite),
        ].join(),
      }
    );
  });

  let previous: ReturnType<typeof listed>;

  effect(() => {
    const current = listed();

    untracked(() => {
      if (current && previous?.asked === current.asked && previous.state !== current.state) {
        answer.reload();
      }

      previous = current;
    });
  });

  let contentsReadAt: number | null = null;

  // The store reads its numbers again after each change of the owner, listed model or not.
  effect(() => {
    const readAt = store.contentsList.updatedAt();

    untracked(() => {
      if (readAt === null || readAt === contentsReadAt) {
        return;
      }

      if (contentsReadAt !== null) {
        answer.reload();
      }

      contentsReadAt = readAt;
    });
  });

  const connection = inject(Connection);

  effect(() => {
    if (connection.restored() > 0) {
      untracked(() => answer.reload());
    }
  });

  return { ...answer, loadedFor: loadedFor.asReadonly() };
}
