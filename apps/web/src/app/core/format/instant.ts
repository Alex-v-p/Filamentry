/** Instants are shown in the owner's time zone, whatever the browser is set to. */

export const DISPLAY_TIME_ZONE = 'Europe/Brussels';

const HOUR_MS = 3_600_000;

// The API sends aware instants. A time without a zone would be read as browser time.
const ZONE_SUFFIX = /(Z|[+-]\d{2}:?\d{2})$/i;

const PARTS_FORMAT = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
});

const MONTH_FORMAT = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  month: 'short',
});

const ZONE_FORMAT = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  timeZoneName: 'short',
});

export function parseInstant(value: string | null | undefined): number | null {
  if (!value || !ZONE_SUFFIX.test(value)) {
    return null;
  }

  const milliseconds = Date.parse(value);

  return Number.isNaN(milliseconds) ? null : milliseconds;
}

function localParts(milliseconds: number): Record<string, string> {
  return Object.fromEntries(
    PARTS_FORMAT.formatToParts(milliseconds).map((part) => [part.type, part.value]),
  );
}

function wallTime(milliseconds: number): string {
  const parts = localParts(milliseconds);

  return `${parts['year']}-${parts['month']}-${parts['day']} ${parts['hour']}:${parts['minute']}`;
}

/** The local day as `YYYY-MM-DD`, for grouping. */
export function localDay(value: string | null | undefined): string | null {
  const instant = parseInstant(value);

  return instant === null ? null : wallTime(instant).slice(0, 10);
}

/** `"15 Jan 2026"` */
export function formatDate(value: string | null | undefined): string | null {
  const instant = parseInstant(value);

  if (instant === null) {
    return null;
  }

  const parts = localParts(instant);

  return `${Number(parts['day'])} ${MONTH_FORMAT.format(instant)} ${parts['year']}`;
}

/**
 * `"18:00"`. In the hour that happens twice when the clocks go back, the zone is added
 * (`"02:30 CEST"`, `"02:30 CET"`), because the time alone would be ambiguous.
 */
export function formatTime(value: string | null | undefined): string | null {
  const instant = parseInstant(value);

  if (instant === null) {
    return null;
  }

  const time = wallTime(instant).slice(11);
  const isRepeated = [-HOUR_MS, HOUR_MS].some(
    (shift) => wallTime(instant + shift) === wallTime(instant),
  );

  if (!isRepeated) {
    return time;
  }

  const zone = ZONE_FORMAT.formatToParts(instant).find((part) => part.type === 'timeZoneName');

  return `${time} ${zone?.value}`;
}

/** `"15 Jan 2026, 18:00"` */
export function formatDateTime(value: string | null | undefined): string | null {
  const date = formatDate(value);

  return date === null ? null : `${date}, ${formatTime(value)}`;
}
