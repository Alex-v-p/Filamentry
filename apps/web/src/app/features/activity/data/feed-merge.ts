/** Putting parts of the history together: older parts, and entries that were written since. */
import { localDay } from '../../../core/format/instant';
import type { Day, Group, NewAnswer } from './activity-types';

/**
 * How far back the question for new entries reaches. An entry gets its moment when it is written,
 * not when it is committed, so one can appear behind the newest one that was read.
 */
export const OVERLAP_MS = 60_000;

export function groupKey(group: Group): string {
  return group.correlation_id ?? group.steps[0].id;
}

export function withOverlap(newestRecordedAt: string): string {
  return new Date(Date.parse(newestRecordedAt) - OVERLAP_MS).toISOString();
}

/** What the page holds, to tell what of an answer it doesn't have yet. */
export interface Held {
  days: readonly Day[];

  /** The newest moment of writing that was taken in. Null: the history was empty. */
  newestRecordedAt: string | null;

  /** There are older parts that aren't loaded. */
  hasOlder: boolean;
}

/**
 * The groups of an answer of `/activity/new` with a step that the page doesn't have, and how many
 * there are in all.
 */
export function freshGroups(answer: NewAnswer, held: Held): { groups: Group[]; count: number } {
  const groups = held.days.flatMap((day) => day.groups);
  const known = new Set(groups.flatMap((group) => group.steps.map((step) => step.id)));
  const stepCounts = new Map(groups.map((group) => [groupKey(group), group.step_count]));
  const oldest = groups.at(-1)?.occurred_at;

  const newest = held.newestRecordedAt === null ? null : Date.parse(held.newestRecordedAt);

  const fresh = answer.groups.filter((group) => {
    // Inside what is loaded the page has every matching entry, so an unknown one is new. Outside
    // it only a later moment of writing tells.
    const isInLoadedPart =
      !held.hasOlder || (oldest !== undefined && group.occurred_at > oldest);
    const stepCount = stepCounts.get(groupKey(group));

    if (stepCount !== undefined && group.step_count > stepCount) {
      return true;
    }

    return group.steps.some(
      (step) =>
        !known.has(step.id) &&
        (isInLoadedPart || newest === null || Date.parse(step.recorded_at) > newest),
    );
  });

  // The server sends at most 100 of its `count`; those that weren't sent are counted as new.
  const count = answer.count - (answer.groups.length - fresh.length);

  return { groups: fresh, count };
}

/**
 * Puts each group at its own time, in the place of an earlier form of it. A group older than what
 * is loaded stays out while there are older parts.
 */
export function mergeGroups(
  days: readonly Day[],
  added: readonly Group[],
  hasOlder: boolean,
): Day[] {
  const oldest = days.at(-1)?.groups.at(-1)?.occurred_at;
  const addedKeys = new Set(added.map(groupKey));
  const kept = days
    .flatMap((day) => day.groups)
    .filter((group) => !addedKeys.has(groupKey(group)));
  const fitting = added.filter(
    (group) => !hasOlder || (oldest !== undefined && group.occurred_at >= oldest),
  );
  const all = [...kept, ...fitting].sort(
    (first, second) => Date.parse(second.occurred_at) - Date.parse(first.occurred_at),
  );

  return byDay(all);
}

/** Adds the part below; a day that was cut in two goes on under its heading. */
export function appendDays(days: readonly Day[], older: readonly Day[]): Day[] {
  return byDay([...days, ...older].flatMap((day) => day.groups));
}

function byDay(groups: readonly Group[]): Day[] {
  const days: Day[] = [];

  for (const group of groups) {
    const day = localDay(group.occurred_at)!;
    const last = days.at(-1);

    if (last?.day === day) {
      last.groups.push(group);
    } else {
      days.push({ day, groups: [group] });
    }
  }

  return days;
}
