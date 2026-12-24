/** "Since when?" of a slot change: what is wrong with a day and time, and the instant of it. */
import { formatTime } from '../../../core/format/instant';
import { LocalDay, LocalTime, resolveLocalTime } from '../../../shared/ui/forms';
import { shortMoment } from './slot-words';

export type SinceWhen = 'now' | 'earlier' | 'unknown';

/** The instant of "Earlier"; null while the day or the time is missing, or doesn't exist. */
export function earlierInstant(day: LocalDay | null, time: LocalTime | null): string | null {
  if (!day || !time) {
    return null;
  }

  const resolved = resolveLocalTime(day, time);

  return resolved.exists ? resolved.instant : null;
}

/**
 * What is wrong with a day and time that are both there and exist; those two have rules of their
 * own. `now` is the server's present, which follows the recording in the demo. `lastChange` is the latest
 * change of this slot, or of the slot the spool comes from.
 */
export function earlierProblem(
  day: LocalDay | null,
  time: LocalTime | null,
  now: string,
  lastChange: string | null,
): string | null {
  if (!time) {
    return 'Enter the time.';
  }

  const instant = earlierInstant(day, time);

  // No day, or a time that the clock skips.
  if (instant === null) {
    return null;
  }

  if (Date.parse(instant) > Date.parse(now)) {
    return `It’s ${formatTime(now)} now. Enter an earlier time.`;
  }

  if (lastChange !== null && Date.parse(instant) < Date.parse(lastChange)) {
    const changed = `${shortMoment(lastChange, Date.parse(now))}, ${formatTime(lastChange)}`;

    return `Choose a time after ${changed}. That’s when this slot last changed.`;
  }

  return null;
}
