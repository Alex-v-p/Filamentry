/** What the page itself adds to an entry: the time, the day, the result word and the undo part. */
import { formatTime, localDay } from '../../../core/format/instant';
import type { StatusKind } from '../../../shared/ui/feedback/status';
import { MONTHS } from '../../../shared/ui/forms/values/date-text';
import { LocalDay, addDays, weekday } from '../../../shared/ui/forms/values/local-time';
import type { IconName } from '../../../shared/ui/icon/icons';
import type { ActorType, Entry, Group, Result } from './activity-types';
import { RESULT_NAMES } from './filter-words';

const WEEKDAY_NAMES = [
  'Monday',
  'Tuesday',
  'Wednesday',
  'Thursday',
  'Friday',
  'Saturday',
  'Sunday',
];

export interface ResultLook {
  words: string;

  kind: StatusKind;

  icon: IconName;
}

const RESULT_LOOKS: Record<Result, { kind: StatusKind; icon: IconName }> = {
  succeeded: { kind: 'ok', icon: 'check' },
  failed: { kind: 'bad', icon: 'x' },
  cancelled: { kind: 'none', icon: 'minus' },
  proposed: { kind: 'warn', icon: 'eye' },
  corrected: { kind: 'none', icon: 'history' },
  undone: { kind: 'none', icon: 'reset' },
  rejected: { kind: 'none', icon: 'x' },
  seen: { kind: 'none', icon: 'eye' },
};

/** There is no icon for a person, so "You" stands without one. */
export const ACTOR_ICONS: Partial<Record<ActorType, IconName>> = {
  app: 'cog',
  connector: 'printer',
  ai: 'ai',
};

export function resultLook(entry: Entry): ResultLook {
  const look = RESULT_LOOKS[entry.result];
  const count = entry.corrected_count;

  // "1 of 2 corrected later"; all of them corrected reads like any other entry.
  if (count && count.corrected < count.total) {
    return { ...RESULT_LOOKS.corrected, words: `${count.corrected} of ${count.total} corrected later` };
  }

  return { ...look, words: RESULT_NAMES[entry.result] };
}

/**
 * The outcome of an entry with steps. The server gives no words for the whole group, so one is
 * shown only when every step reads the same: a failed step must never pass for "Saved".
 */
export function groupLook(group: Group): ResultLook | null {
  const looks = group.steps.map(resultLook);
  const isWhole = group.steps.length === group.step_count;

  return isWhole && looks.every((look) => look.words === looks[0].words) ? looks[0] : null;
}

/** "Today, Thursday 15 January", "Tuesday 13 January", "Friday 12 December 2025" */
export function dayHeading(day: LocalDay, today: LocalDay): string {
  const date = `${WEEKDAY_NAMES[weekday(day)]} ${dayAndMonth(day, today)}`;

  if (day === today) {
    return `Today, ${date}`;
  }

  return day === addDays(today, -1) ? `Yesterday, ${date}` : date;
}

/** "15 January", with the year when it isn't this one. */
export function dayAndMonth(day: LocalDay, today: LocalDay): string {
  const text = `${Number(day.slice(8))} ${MONTHS[Number(day.slice(5, 7)) - 1]}`;
  const year = day.slice(0, 4);

  return today.startsWith(year) ? text : `${text} ${year}`;
}

/** "Showing 12 to 15 January." */
export function shownDays(oldest: LocalDay, newest: LocalDay, today: LocalDay): string {
  if (oldest === newest) {
    return `Showing ${dayAndMonth(newest, today)}.`;
  }

  const isOneMonth = oldest.slice(0, 7) === newest.slice(0, 7);
  const first = isOneMonth ? String(Number(oldest.slice(8))) : dayAndMonth(oldest, today);

  return `Showing ${first} to ${dayAndMonth(newest, today)}.`;
}

/** "That’s everything, back to 2 December 2025." */
export function everythingText(oldestAt: string, today: LocalDay): string {
  return `That’s everything, back to ${dayAndMonth(localDay(oldestAt)!, today)}.`;
}

/** The field names of `changes` in words; a field without one is left unnamed. */
export const FIELD_NAMES: Record<string, string> = {
  name: 'Name',
  notes: 'Notes',
  tags: 'Tags',
  net_g: 'Filament left',
  tare_g: 'Empty spool',
  label: 'Name',
  unit: 'Unit',
  fit: 'Fit',
  url: 'Link',
  aliases: 'Other names',
  collections: 'Collections',
  material: 'Material',
  colour_hex: 'Colour',
  archived: 'Archived',
  favourite: 'Favourite',
  quantity: 'Quantity',
};

/**
 * "Can’t be undone: …", only with the reasons that D9 has words for. Null: nothing is said about
 * it, as for a kind that has no undo.
 */
export function cannotUndoText(entry: Entry): string | null {
  const { availability, reason, by_occurred_at, newer_changes } = entry.undo;

  if (availability !== 'impossible') {
    return null;
  }

  switch (reason) {
    case 'sample_entry':
      return 'Can’t be undone: this is a sample entry.';
    case 'pictures_deleted':
      return 'Can’t be undone: the pictures are gone.';
    case 'changed_since': {
      const field = FIELD_NAMES[Object.keys(newer_changes)[0]];
      const what = field ? `the ${field.toLowerCase()} was` : 'it was';
      const at = by_occurred_at ? ` at ${formatTime(by_occurred_at)}` : '';

      return `Can’t be undone: ${what} changed again${at}.`;
    }
    default:
      return null;
  }
}
