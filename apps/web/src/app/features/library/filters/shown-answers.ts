/**
 * The answers that one part of the page is drawn from, as one resource for one `app-load-state`:
 * they wait for each other, fail together and undo a failed step once.
 */
import { Signal, computed, linkedSignal, untracked } from '@angular/core';

import type { ApiProblem } from '../../../core/api/problem';
import type { Resource } from '../../../core/data/resource';
import type { LibraryAddress } from '../data/library-address';
import { catalogueQuery } from '../data/library-query';
import type { CatalogueAnswer } from './catalogue-answer';

/** The query of the list on screen, as JSON; null while it isn't known. */
export function askedNow(address: LibraryAddress): string | null {
  const question = address.question();

  return question ? JSON.stringify(catalogueQuery(question)) : null;
}

/** What is read of an answer to wait for it, whatever it answers. */
type Part = Pick<
  CatalogueAnswer<unknown>,
  'data' | 'loadedFor' | 'problem' | 'busy' | 'updatedAt' | 'status' | 'reload'
>;

/** Call in an injection context. `also` is the second answer while the page needs one. */
export function showAnswers<Answer>(
  address: LibraryAddress,
  main: CatalogueAnswer<Answer>,
  also: () => Part | null = () => null,
): Resource<Answer> {
  const parts = computed<Part[]>(() => {
    const second = also();

    return second ? [main, second] : [main];
  });

  const isMissing = computed(() => parts().some((part) => part.data() === undefined));

  // What was on screen stays while a newly needed second answer is on its way.
  const data = linkedSignal<{ data: Answer | undefined; isMissing: boolean }, Answer | undefined>({
    source: () => ({ data: main.data(), isMissing: isMissing() }),
    computation: (source, previous) =>
      !source.isMissing || previous?.value !== undefined ? source.data : undefined,
  });

  // Compared with the address itself: an answer of an earlier visit is outdated from the start.
  const outdated = computed(() => {
    const asked = askedNow(address);

    return (
      data() !== undefined &&
      parts().some((part) => part.data() === undefined || part.loadedFor() !== asked)
    );
  });

  // The first failure stays the failure until none is left, so that it counts once.
  const problem = linkedSignal<ApiProblem[], ApiProblem | null>({
    source: () => {
      const asked = askedNow(address);

      // While another question is read again, its earlier failure doesn't count: nothing has
      // failed yet, and a step must not be undone for it.
      return parts()
        .filter((part) => !part.busy() || part.loadedFor() === asked)
        .flatMap((part) => part.problem() ?? []);
    },
    computation: (problems, previous) => {
      const earlier = previous?.value;

      return earlier && problems.includes(earlier) ? earlier : (problems[0] ?? null);
    },
  });

  const busy = computed(() => parts().some((part) => part.busy()));

  const updatedAt: Signal<number | null> = computed(() => {
    const times = parts().map((part) => part.updatedAt());

    return times.includes(null) ? null : Math.min(...(times as number[]));
  });

  // An answer that couldn't be reached while this part of the page was away is asked again.
  untracked(() =>
    parts()
      .filter((part) => !part.busy() && part.problem()?.isConnectionProblem)
      .forEach((part) => part.reload()),
  );

  return {
    data,
    status: computed(() => {
      if (data() !== undefined) {
        return main.status();
      }

      if (parts().some((part) => part.status() === 'failed')) {
        return 'failed';
      }

      return main.status() === 'idle' ? 'idle' : 'loading';
    }),
    problem,
    busy,
    refreshing: computed(() => busy() && data() !== undefined),
    refreshFailed: computed(() => problem() !== null && data() !== undefined),
    outdated,
    ageSeconds: main.ageSeconds,
    updatedAt,
    reload: () => parts().forEach((part) => part.reload()),
    setter: main.setter,
    change: main.change,
  };
}
