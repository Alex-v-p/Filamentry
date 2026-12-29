/** "Since when?" of a slot change: what is wrong with a day and time, and the instant of it. */
import { formatTime } from '../../../core/format/instant';
import { LocalDay, LocalTime, resolveLocalTime } from '../../../shared/ui/forms';
import { parseTime } from '../../../shared/ui/forms/values/time-text';
import { dayMonth } from '../forms/dates';

export type SinceWhen = 'now' | 'earlier' | 'unknown';

/** The instant of "Earlier"; null while the day or the time is missing, or doesn't exist. */
export function earlierInstant(day: LocalDay | null, time: LocalTime | null): string | null {
  const parsed = parseTime(time ?? '');
  if (!day || !parsed.value) {
    return null;
  }

  const resolved = resolveLocalTime(day, parsed.value);

  return resolved.exists ? resolved.instant : null;
}

/**
 * What is wrong with the time, for the day that goes with it; an empty day has a rule of its own.
 * `now` is the server's present, which follows the recording in the demo. `lastChange` is the
 * latest change of this slot, or of the slot the spool comes from.
 */
export function earlierProblem(
  day: LocalDay | null,
  time: LocalTime | null,
  now: string,
  lastChange: string | null,
): string | null {
  const parsed = parseTime(time ?? '');
  if (parsed.problem) {
    return parsed.problem;
  }

  if (!parsed.value) {
    return 'Enter the time.';
  }

  if (!day) {
    return null;
  }

  const resolved = resolveLocalTime(day, parsed.value);
  if (!resolved.exists) {
    return 'This time doesn’t exist, the clock went forward. Choose another.';
  }

  const instant = resolved.instant;
  if (Date.parse(instant) > Date.parse(now)) {
    return `It’s ${formatTime(now)} now. Enter an earlier time.`;
  }

  if (lastChange !== null && Date.parse(instant) < Date.parse(lastChange)) {
    // With the day also for today, where the short form would repeat the time.
    const changed = `${dayMonth(lastChange, Date.parse(now))}, ${formatTime(lastChange)}`;

    return `Choose ${changed} or a later time. That’s when this slot last changed.`;
  }

  return null;
}
