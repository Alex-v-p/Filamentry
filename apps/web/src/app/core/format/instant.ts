/** Instants are shown in the owner's time zone, whatever the browser is set to. */

export const DISPLAY_TIME_ZONE = 'Europe/Brussels';

const HOUR_MS = 3_600_000;
const DAY_MS = 86_400_000;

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

const WEEKDAY_FORMAT = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  weekday: 'short',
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

/** Whole local days from now to the instant, negative for the past. */
export function calendarDistance(value: string | null | undefined, nowMs: number): number | null {
  const day = localDay(value);
  const today = localDay(new Date(nowMs).toISOString());

  return day && today ? Math.round((Date.parse(day) - Date.parse(today)) / DAY_MS) : null;
}

/** An explicit calendar date, with the weekday this year and the year otherwise. */
export function calendarDate(
  value: string | null | undefined,
  nowMs: number,
  options: { full?: boolean; nearFuture?: boolean; weekday?: boolean } = {},
): string | null {
  const date = formatDate(value);

  if (date === null) {
    return null;
  }

  const withWeekday =
    options.weekday === false ? '' : `${WEEKDAY_FORMAT.format(parseInstant(value)!)} `;
  if (options.full) {
    return withWeekday + date;
  }

  const day = localDay(value)!;
  const today = localDay(new Date(nowMs).toISOString())!;
  const days = calendarDistance(value, nowMs)!;

  return day.slice(0, 4) === today.slice(0, 4) || (options.nearFuture && days > 0 && days <= 6)
    ? withWeekday + date.slice(0, -5)
    : date;
}

export function calendarDay(value: string | null | undefined, nowMs: number): string | null {
  switch (calendarDistance(value, nowMs)) {
    case -1:
      return 'yesterday';
    case 0:
      return 'today';
    case 1:
      return 'tomorrow';
    default:
      return calendarDate(value, nowMs);
  }
}

/** "15 Jan 2026" for callers that require the complete date. */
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

/** "today, 19:45" or "Thu 15 Jan, 19:45" in the app's time zone. */
export function formatDateTime(
  value: string | null | undefined,
  nowMs = Date.now(),
): string | null {
  return joinDayAndTime(calendarDay(value, nowMs), formatTime(value));
}

export function joinDayAndTime(
  day: string | null,
  time: string | null,
  between = ', ',
): string | null {
  return day === null || time === null ? null : `${day}${between}${time}`;
}
