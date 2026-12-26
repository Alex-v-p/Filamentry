/** Small pieces of wording that several blocks of the Printer pages share. */
import { formatTime, parseInstant } from '../../../core/format/instant';
import { formatDuration } from '../../../core/format/duration';

/** `"18:36"`, or "Unknown". */
export function clockTime(value: string | null | undefined): string {
  return formatTime(value) ?? 'Unknown';
}

/** `"45 min left"`, under a minute "Less than 1 min left"; null when the printer doesn't say. */
export function timeLeftText(remainingS: number | null): string | null {
  if (remainingS === null) {
    return null;
  }

  return remainingS < 60 ? 'Less than 1 min left' : `${formatDuration(remainingS)} left`;
}

/** `"8 s"`, `"5 min"`, in whole minutes that passed; null when the age isn't known. */
export function ageText(at: string | null | undefined, nowMs: number): string | null {
  const instant = parseInstant(at);

  if (instant === null) {
    return null;
  }

  const seconds = Math.max(0, Math.floor((nowMs - instant) / 1000));

  return seconds < 60 ? `${seconds} s` : formatDuration(seconds - (seconds % 60));
}

/** `"8 s ago"`, `"5 min ago"`; null when the age isn't known. */
export function agoText(at: string | null | undefined, nowMs: number): string | null {
  const age = ageText(at, nowMs);

  return age === null ? null : `${age} ago`;
}

export function celsius(value: number | null | undefined): string {
  return value === null || value === undefined ? 'Unknown' : `${Math.round(value)} °C`;
}

export function printName(print: { label: string | null }): string {
  return print.label ?? 'Unnamed print';
}
