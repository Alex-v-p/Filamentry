/** The dates of a tile, as D1 writes them. Days are those of Europe/Brussels. */
import { formatDate, formatTime, localDay } from '../../../core/format/instant';

const DAY_MS = 86_400_000;

const WEEKDAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Brussels', weekday: 'short' });

/** `"14 Jan"`, with the year when it isn't this one. */
export function shortDate(value: string, nowMs: number): string | null {
  const date = formatDate(value);

  if (date === null) {
    return null;
  }

  const thisYear = localDay(new Date(nowMs).toISOString())!.slice(0, 4);

  return date.endsWith(thisYear) ? date.slice(0, -5) : date;
}

function daysFrom(value: string, nowMs: number): number {
  const day = Date.parse(localDay(value)!);
  const today = Date.parse(localDay(new Date(nowMs).toISOString())!);

  return Math.round((day - today) / DAY_MS);
}

/** `"tonight at 19:16"`, `"tomorrow at 08:10"`, `"Sat 17 Jan at 10:49"`. */
export function plannedMoment(value: string, nowMs: number): string | null {
  const time = formatTime(value);

  if (time === null) {
    return null;
  }

  const days = daysFrom(value, nowMs);

  if (days === 0) {
    return `${Number(time.slice(0, 2)) >= 17 ? 'tonight' : 'today'} at ${time}`;
  }

  if (days === 1) {
    return `tomorrow at ${time}`;
  }

  return `${WEEKDAY.format(Date.parse(value))} ${shortDate(value, nowMs)} at ${time}`;
}

/** `"today at 09:12"`, `"yesterday at 20:41"`, `"on 12 Jan"`. */
export function pastMoment(value: string, nowMs: number): string | null {
  const time = formatTime(value);

  if (time === null) {
    return null;
  }

  const days = daysFrom(value, nowMs);

  if (days === 0) {
    return `today at ${time}`;
  }

  return days === -1 ? `yesterday at ${time}` : shortDate(value, nowMs);
}
