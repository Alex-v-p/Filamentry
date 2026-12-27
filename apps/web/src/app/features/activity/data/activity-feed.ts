/**
 * The loaded history: the newest part, the older ones that were asked for, and what was written
 * since, which waits until the owner asks for it.
 */
import { computed, inject, linkedSignal, signal, untracked } from '@angular/core';
import { Observable, firstValueFrom, of, tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { Polling } from '../../../core/data/poller';
import { createResource } from '../../../core/data/resource';
import type { ActivityQuery } from './activity-address';
import type { DaysAnswer, Group, NewAnswer, Totals } from './activity-types';
import { appendDays, freshGroups, groupKey, mergeGroups, withOverlap } from './feed-merge';

/** How often new entries are asked for while the page is visible (D9, "New entries"). */
export const NEW_EVERY_MS = 30_000;

const NOTHING_NEW: { groups: Group[]; count: number; totals: Totals | null } = {
  groups: [],
  count: 0,
  totals: null,
};

export type ActivityFeed = ReturnType<typeof createFeed>;

/** Call in an injection context. */
export function createFeed(query: () => ActivityQuery) {
  const api = inject(ApiClient);

  const load = (wanted: ActivityQuery) => api.get('/api/v1/activity/days', { query: wanted });

  const first = createResource<ActivityQuery, DaysAnswer>({
    params: query,
    load,
    keepPrevious: true,
  });

  // Each of these starts anew with another first part.
  const days = linkedSignal(() => first.data()?.days ?? []);
  const older = linkedSignal(() => first.data()?.older ?? null);
  const totals = linkedSignal(() => first.data()?.totals ?? null);
  const newestRecordedAt = linkedSignal(() => first.data()?.totals.newest_recorded_at ?? null);
  const waiting = linkedSignal(() => {
    first.data();

    return NOTHING_NEW;
  });
  const parts = linkedSignal(() => {
    first.data();

    return 1;
  });

  /** The entries of own actions, which never wait behind "Show 1 new entry". */
  const ownEventIds = new Set<string>();

  const isLoadingOlder = signal(false);
  const olderFailed = signal(false);

  const checkForNew = (): Observable<NewAnswer | null> => {
    const loaded = untracked(first.data);

    if (!loaded || untracked(first.outdated) || untracked(first.busy)) {
      return of(null);
    }

    const since = untracked(newestRecordedAt);
    const wanted = {
      ...untracked(query),
      ...(since && { recorded_after: withOverlap(since) }),
    };

    return api.get('/api/v1/activity/new', { query: wanted }).pipe(
      tap((answer) => {
        // An answer about other filters says nothing about this list.
        if (untracked(first.data) !== loaded) {
          return;
        }

        const found = freshGroups(answer, {
          days: untracked(days),
          newestRecordedAt: since,
          hasOlder: untracked(older) !== null,
        });

        waiting.set({ ...found, totals: answer.totals });
      }),
    );
  };

  const poller = inject(Polling).watch('activity-new', {
    load: checkForNew,
    intervalMs: NEW_EVERY_MS,
  });

  /** Puts the waiting entries in their places and returns them. */
  const showNew = (): Group[] => {
    const { groups, count, totals: latest } = waiting();

    // More than the server sends at a time: the list is read again.
    if (count > groups.length) {
      first.reload();

      return [];
    }

    days.set(mergeGroups(days(), groups, older() !== null));

    if (latest) {
      totals.set(latest);
      newestRecordedAt.set(latest.newest_recorded_at);
    }

    waiting.set(NOTHING_NEW);

    return groups;
  };

  /** Returns the key of the first group that came, when there is one. */
  const showOlder = async (): Promise<string | null> => {
    const loaded = first.data();
    const before = older();

    if (!before || isLoadingOlder()) {
      return null;
    }

    isLoadingOlder.set(true);
    olderFailed.set(false);

    try {
      const answer = await firstValueFrom(load({ ...query(), before }));

      if (first.data() !== loaded) {
        return null;
      }

      days.set(appendDays(days(), answer.days));
      older.set(answer.older);
      totals.set(answer.totals);
      parts.update((count) => count + 1);

      const added = answer.days[0]?.groups[0];

      return added ? groupKey(added) : null;
    } catch {
      olderFailed.set(true);

      return null;
    } finally {
      isLoadingOlder.set(false);
    }
  };

  const readParts = async (showsAll: boolean): Promise<void> => {
    const loaded = first.data();
    const wanted = query();
    const since = newestRecordedAt();
    let answer = await firstValueFrom(load(wanted));
    let found = answer.days;

    for (let part = 1; part < parts() && answer.older; part++) {
      answer = await firstValueFrom(load({ ...wanted, before: answer.older }));
      found = appendDays(found, answer.days);
    }

    if (first.data() !== loaded) {
      return;
    }

    const shownIds = new Set(
      days().flatMap((day) => day.groups.flatMap((group) => group.steps.map((step) => step.id))),
    );
    const isOfOthers = (group: Group) =>
      !showsAll &&
      since !== null &&
      group.steps.every(
        (step) =>
          !ownEventIds.has(step.id) &&
          !shownIds.has(step.id) &&
          Date.parse(step.recorded_at) > Date.parse(since),
      );
    const shown = found
      .map((day) => ({ ...day, groups: day.groups.filter((group) => !isOfOthers(group)) }))
      .filter((day) => day.groups.length > 0);

    days.set(shown);
    older.set(answer.older);
    totals.set(answer.totals);
    poller.refresh();
  };

  /**
   * Reads the loaded parts again after an own action, whose effect shows at once: states and
   * buttons of older entries change with it. What others wrote meanwhile keeps waiting, except
   * when the entry of the action isn't known (null).
   */
  const readAgain = (ownEventId: string | null): Promise<void> => {
    if (ownEventId !== null) {
      ownEventIds.add(ownEventId);
    }

    return readParts(ownEventId === null);
  };

  /** Reads the states of the loaded entries again, when something else turned out to be first. */
  const readStates = (): Promise<void> => readParts(false);

  return {
    first,
    days: days.asReadonly(),
    hasOlder: computed(() => older() !== null),
    totals: totals.asReadonly(),
    newCount: computed(() => waiting().count),
    isLoadingOlder: isLoadingOlder.asReadonly(),
    olderFailed: olderFailed.asReadonly(),
    showNew,
    showOlder,
    readAgain,
    readStates,
  };
}
