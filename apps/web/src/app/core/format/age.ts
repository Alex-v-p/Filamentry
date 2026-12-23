import { parseInstant } from './instant';

/** How far a time may lie in the future before it is a clock problem (mirrors the API). */
export const CLOCK_TOLERANCE_S = 5;

export function ageSeconds(value: string | null | undefined, nowMs: number): number | null {
  const instant = parseInstant(value);

  if (instant === null) {
    return null;
  }

  const seconds = (nowMs - instant) / 1000;

  return seconds < -CLOCK_TOLERANCE_S ? null : Math.max(0, seconds);
}

/** `"just now"`, `"40 s ago"`, `"5 min ago"`, `"3 h ago"`, `"2 days ago"`; `null` if unknown. */
export function formatAge(value: string | null | undefined, nowMs: number): string | null {
  const seconds = ageSeconds(value, nowMs);

  if (seconds === null) {
    return null;
  }

  if (seconds < 5) {
    return 'just now';
  }

  if (seconds < 60) {
    return `${Math.floor(seconds)} s ago`;
  }

  if (seconds < 3600) {
    return `${Math.floor(seconds / 60)} min ago`;
  }

  if (seconds < 86_400) {
    return `${Math.floor(seconds / 3600)} h ago`;
  }

  const days = Math.floor(seconds / 86_400);

  return days === 1 ? '1 day ago' : `${days} days ago`;
}
