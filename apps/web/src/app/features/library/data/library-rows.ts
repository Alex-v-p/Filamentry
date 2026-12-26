/**
 * The rows of the list, and how a new answer meets those on screen. Someone looking at the list
 * must not see tiles change place: a refresh or "Show 24 more" of the same question only changes
 * values and adds below (D1, criteria 17 and 40). The server's order is taken for a new question
 * and a fresh visit.
 */
import { computed, Signal } from '@angular/core';

import type { Resource } from '../../../core/data/resource';
import type { CatalogueQuery } from './library-query';
import type { CatalogueList, LibraryPlace, ModelSummary } from './library-types';

export interface AskedRows {
  query: CatalogueQuery;

  shown: number;

  place: string;

  /** Counts the visits of the Library; a new one starts from the server's order again. */
  visit: number;
}

export interface ListRows extends CatalogueList {
  place: string;

  question: string;

  visit: number;

  shown: number;

  /** Models that the server's answer has and the list leaves out until "Show them". */
  waiting: number;

  /** When these rows were first read from the server's order, in milliseconds. */
  since: number;
}

export function placeKey(place: LibraryPlace): string {
  return 'id' in place ? `${place.kind}:${place.id}` : place.kind;
}

/** The rows on screen that the new answer has to leave in their places, or null. */
function rowsToKeep(previous: ListRows | undefined, asked: AskedRows): ListRows | null {
  const isSame =
    previous !== undefined &&
    previous.items.length > 0 &&
    previous.place === asked.place &&
    previous.question === JSON.stringify(asked.query) &&
    previous.visit === asked.visit &&
    asked.shown >= previous.shown;

  return isSame ? previous : null;
}

/** How many rows to ask for: also those that "Show them" put on top of the ones shown. */
export function rowsToAsk(previous: ListRows | undefined, asked: AskedRows): number {
  const kept = rowsToKeep(previous, asked);

  if (!kept) {
    return asked.shown;
  }

  return Math.max(asked.shown, kept.items.length + asked.shown - kept.shown);
}

/**
 * @param isOwnChange The owner changed something, so a model may have left the list or come back.
 */
export function mergeRows(
  previous: ListRows | undefined,
  asked: AskedRows,
  answer: CatalogueList,
  isOwnChange: boolean,
): ListRows {
  const about = {
    place: asked.place,
    question: JSON.stringify(asked.query),
    visit: asked.visit,
    shown: asked.shown,
  };
  const kept = rowsToKeep(previous, asked);

  if (!kept) {
    return { ...answer, ...about, waiting: 0, since: Date.now() };
  }

  const fresh = new Map(answer.items.map((item) => [item.id, item]));
  const known = new Set(kept.items.map((item) => item.id));
  const isWholeList = answer.items.length >= answer.total;
  const items: ModelSummary[] = kept.items.flatMap((item) => {
    // A row beyond what was answered may only have moved down; it stays as it was.
    const gone = isWholeList || isOwnChange ? [] : [item];

    return fresh.get(item.id) ?? gone;
  });
  const isMore = asked.shown > kept.shown;

  if (isOwnChange) {
    // What came back, such as after Undo, goes where the server has it.
    answer.items.forEach((item, index) => {
      if (!known.has(item.id)) {
        items.splice(index, 0, item);
      }
    });
  } else if (isMore) {
    items.push(...answer.items.filter((item) => !known.has(item.id)));
  }

  // New models stay uncounted until "Show them" or the next visit. A list that was answered in
  // full counts its rows, so that one model gone and another added elsewhere doesn't hide either.
  let total = answer.total;

  if (!isMore && !isOwnChange) {
    total = isWholeList ? items.length : Math.min(answer.total, kept.total);
  }

  const waiting = answer.total - total;

  return {
    ...answer,
    ...about,
    items: items.slice(0, rowsToAsk(previous, asked)),
    total,
    waiting,
    since: kept.since,
  };
}

/**
 * The same resource, without the rows of another list: under a new title the old rows would pass
 * for that list's models, and a failure would hide behind them.
 */
export function withoutOtherLists<Data>(
  resource: Resource<Data>,
  isOtherList: Signal<boolean>,
): Resource<Data> {
  const unless = <Value>(value: Signal<Value>, instead: Value) =>
    computed(() => (isOtherList() ? instead : value()));

  return {
    ...resource,
    data: unless<Data | undefined>(resource.data, undefined),
    status: computed(() => {
      if (!isOtherList()) {
        return resource.status();
      }

      if (resource.busy()) {
        return 'loading';
      }

      return resource.problem() ? 'failed' : 'idle';
    }),
    refreshing: unless(resource.refreshing, false),
    refreshFailed: unless(resource.refreshFailed, false),
    outdated: unless(resource.outdated, false),
    ageSeconds: unless(resource.ageSeconds, null),
    updatedAt: unless(resource.updatedAt, null),
  };
}

/**
 * The same resource, while a page doesn't know its question yet: loading or failed as the read it
 * waits for, and trying again repeats that read.
 */
export function awaitingQuestion(
  resource: Resource<ListRows>,
  isAwaiting: Signal<boolean>,
  awaited: Pick<Resource<unknown>, 'status' | 'problem' | 'busy' | 'reload'>,
): Resource<ListRows> {
  const from = <Value>(own: Signal<Value>, other: Signal<Value>) =>
    computed(() => (isAwaiting() ? other() : own()));

  return {
    ...resource,
    status: computed(() => {
      if (!isAwaiting()) {
        return resource.status();
      }

      return awaited.status() === 'failed' ? 'failed' : 'loading';
    }),
    problem: from(resource.problem, awaited.problem),
    busy: from(resource.busy, awaited.busy),
    reload: () => (isAwaiting() ? awaited.reload() : resource.reload()),
  };
}
