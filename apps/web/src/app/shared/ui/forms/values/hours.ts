import { DISPLAY_TIME_ZONE } from '../../../../core/format/instant';
import { LocalDay, LocalTime, addDays, minutesOf, resolveLocalTime } from './local-time';
import { parseTime } from './time-text';

/** One period of a day. An end before the start is on the next day. */
export interface HoursRow {
  from: LocalTime;
  to: LocalTime;
}

export type HoursPart = 'from' | 'to';

export interface HoursText {
  from: string;
  to: string;
}

export interface HoursMistake {
  row: number;
  part: HoursPart;
  message: string;
  /** Nothing typed yet: said on saving, not on moving from one field to the next. */
  isEmpty: boolean;
}

export const WHOLE_DAY: HoursRow = { from: '00:00', to: '24:00' };

/** Weekdays count from Monday, 0, as `weekday` does. */
export const EVERY_DAY: readonly number[] = [0, 1, 2, 3, 4, 5, 6];

/** Rows that hold for the same days of the week. */
export interface HoursGroup {
  days: readonly number[];
  rows: readonly HoursRow[];
}

export interface HoursContext {
  /** The days the rows being read stand for. */
  days?: readonly number[];

  /** The other groups of the week; they can't overlap these rows either. */
  others?: readonly HoursGroup[];
}

const DAY_MINUTES = 24 * 60;
const WEEK_MINUTES = 7 * DAY_MINUTES;

export function endsNextDay({ from, to }: HoursRow): boolean {
  return minutesOf(to) < minutesOf(from);
}

export function readHours(
  rows: readonly HoursText[],
  { days = EVERY_DAY, others = [] }: HoursContext = {},
): {
  /** Rows that can't be read yet are left out. */
  value: HoursRow[];
  mistakes: HoursMistake[];
} {
  const mistakes: HoursMistake[] = [];
  const read: HoursRow[] = [];
  const otherRows = others.flatMap((group) => group.rows.map((row) => ({ row, days: group.days })));

  rows.forEach((text, index) => {
    const from = readPart(text.from, index, 'from', mistakes);
    const to = readPart(text.to, index, 'to', mistakes);

    if (from === null || to === null) {
      return;
    }

    const row = { from, to };
    const message =
      from === to
        ? 'Start and end are the same. Remove this row if you’re never home.'
        : overlapMistake(row, days, [...read.map((item) => ({ row: item, days })), ...otherRows]);

    if (message) {
      const isAboutEnd = typeof message !== 'string';

      mistakes.push({
        row: index,
        part: isAboutEnd ? 'to' : 'from',
        message: isAboutEnd ? message.end : message,
        isEmpty: false,
      });
    }

    read.push(row);
  });

  return { value: read, mistakes };
}

/**
 * The hours on one real day as UTC instants. A start or end that the clock skips is the moment of
 * the jump; a time that happens twice is the first one. So a whole day lasts 23, 24 or 25 hours.
 */
export function hoursOnDay(
  day: LocalDay,
  row: HoursRow,
  timeZone = DISPLAY_TIME_ZONE,
): { from: string; to: string } {
  const lastDay = endsNextDay(row) ? addDays(day, 1) : day;

  return { from: instantOf(day, row.from, timeZone), to: instantOf(lastDay, row.to, timeZone) };
}

function instantOf(day: LocalDay, time: LocalTime, timeZone: string): string {
  const resolved = resolveLocalTime(day, time, timeZone);

  return resolved.exists ? resolved.instant : resolved.jumpInstant;
}

function readPart(
  text: string,
  row: number,
  part: HoursPart,
  mistakes: HoursMistake[],
): LocalTime | null {
  const parsed = parseTime(text, { isEnd: part === 'to' });

  if (parsed.value === null) {
    mistakes.push({
      row,
      part,
      message: parsed.problem ?? 'Enter a time.',
      isEmpty: parsed.problem === null,
    });
  }

  return parsed.value;
}

/** Text about the start, or `{ end }` when only the end runs into the other period. */
function overlapMistake(
  row: HoursRow,
  days: readonly number[],
  earlier: readonly { row: HoursRow; days: readonly number[] }[],
): string | { end: string } | null {
  const clashes = earlier.flatMap((other) => {
    const clash = findClash(weekSpans(row, days), weekSpans(other.row, other.days));

    return clash ? [{ ...clash, period: other.row }] : [];
  });

  // A later start comes first: ending earlier wouldn't help a row that also starts inside.
  const clash = clashes.find((found) => found.startsInside) ?? clashes[0];

  if (!clash) {
    return null;
  }

  const { from, to } = clash.period;
  const lead = `This overlaps with ${from} to ${to}.`;

  if (!clash.startsInside) {
    return { end: `${lead} End at ${from} or earlier.` };
  }

  // After a period that lasts until midnight there is no later start on the same day.
  return to === '24:00' ? lead : `${lead} Start at ${to} or later.`;
}

/** A period in minutes since Monday 00:00. A night runs on into the next day. */
interface WeekSpan {
  start: number;
  end: number;
}

function weekSpans(row: HoursRow, days: readonly number[]): WeekSpan[] {
  const from = minutesOf(row.from);
  const to = minutesOf(row.to) + (endsNextDay(row) ? DAY_MINUTES : 0);

  return days.map((day) => ({ start: day * DAY_MINUTES + from, end: day * DAY_MINUTES + to }));
}

/** A clash where the start lies inside the other period wins over one that only the end has. */
function findClash(
  mine: readonly WeekSpan[],
  theirs: readonly WeekSpan[],
): { startsInside: boolean } | null {
  let found: { startsInside: boolean } | null = null;

  for (const own of mine) {
    for (const other of theirs) {
      // A week earlier or later too: Sunday night runs into Monday.
      for (const shift of [-WEEK_MINUTES, 0, WEEK_MINUTES]) {
        const start = other.start + shift;

        if (own.start < other.end + shift && start < own.end) {
          if (own.start >= start) {
            return { startsInside: true };
          }

          found = { startsInside: false };
        }
      }
    }
  }

  return found;
}
