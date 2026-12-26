/* "today, 17:32", "tomorrow 07:00": moments in words, in the app's time zone. */
import { formatDateTime, formatTime, localDay } from '../../../core/format/instant';

const DAY_MS = 86_400_000;

export function momentWords(value: string, nowMs: number, separator = ' '): string {
  const day = localDay(value);
  const dayAt = (offset: number) => localDay(new Date(nowMs + offset * DAY_MS).toISOString());

  if (day !== null && day === dayAt(0)) {
    return `today${separator}${formatTime(value)}`;
  }

  if (day !== null && day === dayAt(1)) {
    return `tomorrow${separator}${formatTime(value)}`;
  }

  return formatDateTime(value) ?? '';
}
