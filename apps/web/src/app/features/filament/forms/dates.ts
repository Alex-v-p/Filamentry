/** Days and moments as the pages of a spool write them (H1, H24, H40). */
import { formatDate, formatTime, localDay, parseInstant } from '../../../core/format/instant';

const WEEKDAY = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Europe/Brussels',
  weekday: 'short',
});

/** "13 Jan", with the year when it is another one. */
export function dayMonth(value: string, nowMs: number): string {
  const date = formatDate(value) ?? 'Unknown';
  const year = localDay(new Date(nowMs).toISOString())!.slice(0, 4);

  return date.endsWith(` ${year}`) ? date.slice(0, -5) : date;
}

/** "Today, 18:01" or "Tue 13 Jan, 18:40". */
export function lineMoment(value: string | null, nowMs: number, lowerCaseToday = false): string {
  const instant = parseInstant(value);

  if (instant === null) {
    return 'Unknown';
  }

  const isToday = localDay(value) === localDay(new Date(nowMs).toISOString());
  const today = lowerCaseToday ? 'today' : 'Today';
  const day = isToday ? today : `${WEEKDAY.format(instant)} ${dayMonth(value!, nowMs)}`;

  return `${day}, ${formatTime(value)}`;
}
