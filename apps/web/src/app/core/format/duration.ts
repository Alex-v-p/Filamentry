/** Below an hour a part of a minute counts as a whole one; from an hour on to the nearest. */
export function shownMinutes(seconds: number): number {
  return seconds < 3600 ? Math.ceil(seconds / 60) : Math.round(seconds / 60);
}

/** `"1 h 30 min"`, seconds only below a minute; `null` when unknown. */
export function formatDuration(seconds: number | null | undefined): string | null {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) {
    return null;
  }

  if (seconds < 60) {
    return `${Math.floor(seconds)} s`;
  }

  const totalMinutes = shownMinutes(seconds);
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;

  if (hours === 0) {
    return `${minutes} min`;
  }

  return minutes === 0 ? `${hours} h` : `${hours} h ${minutes} min`;
}
