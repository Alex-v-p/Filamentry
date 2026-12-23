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

const DAY_MINUTES = 24 * 60;

export function endsNextDay({ from, to }: HoursRow): boolean {
  return minutesOf(to) < minutesOf(from);
}

export function readHours(rows: readonly HoursText[]): {
  /** Rows that can't be read yet are left out. */
  value: HoursRow[];
  mistakes: HoursMistake[];
} {
  const mistakes: HoursMistake[] = [];
  const read: { index: number; row: HoursRow }[] = [];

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
        : overlapMistake(row, read);

    if (message) {
      const isAboutEnd = typeof message !== 'string';

      mistakes.push({
        row: index,
        part: isAboutEnd ? 'to' : 'from',
        message: isAboutEnd ? message.end : message,
        isEmpty: false,
      });
    }

    read.push({ index, row });
  });

  return { value: read.map(({ row }) => row), mistakes };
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
  earlier: readonly { row: HoursRow }[],
): string | { end: string } | null {
  const other = earlier.find((item) => overlaps(item.row, row))?.row;

  if (!other) {
    return null;
  }

  const lead = `This overlaps with ${other.from} to ${other.to}.`;
  const startsInside = pieces(other).some(
    ([start, end]) => minutesOf(row.from) >= start && minutesOf(row.from) < end,
  );

  if (!startsInside) {
    return { end: `${lead} End at ${other.from} or earlier.` };
  }

  // After a period that lasts until midnight there is no later start on the same day.
  return other.to === '24:00' ? lead : `${lead} Start at ${other.to} or later.`;
}

function overlaps(first: HoursRow, second: HoursRow): boolean {
  return pieces(first).some(([start, end]) =>
    pieces(second).some(([otherStart, otherEnd]) => start < otherEnd && otherStart < end),
  );
}

/** Minutes of the day. The part after midnight counts too, because the hours repeat daily. */
function pieces(row: HoursRow): [number, number][] {
  const from = minutesOf(row.from);
  const to = minutesOf(row.to);

  return endsNextDay(row)
    ? [
        [from, DAY_MINUTES],
        [0, to],
      ]
    : [[from, to]];
}
