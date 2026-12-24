/**
 * One answer of the catalogue about the list on screen. It is asked again for another question,
 * and when the list was read again or got other models or stars, such as after archiving one.
 */
import { Signal, computed, effect, untracked } from '@angular/core';
import { Observable } from 'rxjs';

import { Resource, createResource } from '../../../core/data/resource';
import { CatalogueQuery, LibraryQuestion, catalogueQuery } from '../data/library-query';
import { LibraryStore } from '../data/library-store';

/** Call in an injection context. A null question asks nothing. */
export function createCatalogueAnswer<Answer>(
  question: Signal<LibraryQuestion | null>,
  store: LibraryStore,
  load: (query: CatalogueQuery) => Observable<Answer>,
): Resource<Answer> {
  const answer = createResource<CatalogueQuery, Answer>({
    params: () => {
      const asked = question();

      return asked ? catalogueQuery(asked) : undefined;
    },
    load,
    keepPrevious: true,
  });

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

  return answer;
}
