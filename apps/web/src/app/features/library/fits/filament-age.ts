/** "Filament as of 14:05": the age of a kept answer. Days are those of Europe/Brussels. */
import { formatTime, localDay } from '../../../core/format/instant';
import { shortDate } from '../tiles/tile-dates';

const DAY_MS = 86_400_000;

export function filamentAsOf(atMs: number, nowMs: number): string {
  const at = new Date(atMs).toISOString();
  const time = formatTime(at);
  const today = localDay(new Date(nowMs).toISOString())!;
  const days = Math.round((Date.parse(today) - Date.parse(localDay(at)!)) / DAY_MS);
  let moment = `${time}`;

  if (days === 1) {
    moment = `yesterday at ${time}`;
  } else if (days > 1) {
    moment = `${shortDate(at, nowMs)} at ${time}`;
  }

  return `Filament as of ${moment}. It may have changed since.`;
}
