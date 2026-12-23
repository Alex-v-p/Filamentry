/**
 * Writes moments as board P12, in the owner's time zone. The text depends on "now", so callers
 * pass the shared clock and the text keeps ticking.
 */
import { CLOCK_TOLERANCE_S } from '../../../core/format/age';
import {
  DISPLAY_TIME_ZONE,
  formatDate,
  formatTime,
  localDay,
  parseInstant,
} from '../../../core/format/instant';

/**
 * - `live`: the printer and camera, with seconds (`"8 s ago"`).
 * - `recent`: relative under an hour ago (`"Just now"`, `"5 min ago"`).
 * - `moment`: always a day and time, for plans.
 */
export type TimeStyle = 'live' | 'recent' | 'moment';

export interface WhenOptions {
  style?: TimeStyle;
  /** A time that isn't certain: `"about 19:01"`. */
  expected?: boolean;
  /** On the item itself the time shows also for a day further away. */
  withTime?: boolean;
  /**
   * The full date and time with the year, never "today" or an age: for a demo item while another
   * printer source is set, because its dates are those of the recording.
   */
  fullDate?: boolean;
  /** The text starts a line: `"Today 19:01"`. */
  capital?: boolean;
}

export interface WhenText {
  text: string;
  /** `"Thu 15 Jan 2026, 18:16"`, shown on hover and focus of a relative time. */
  full: string;
  isRelative: boolean;
}

export interface WeightAge {
  days: number;
  /** `"today"`, `"yesterday"`, `"94 days ago"`. */
  text: string;
  /** Still used, but marked. */
  isOld: boolean;
}

const DAY_MS = 86_400_000;

export const DEFAULT_OLD_AFTER_DAYS = 30;

const WEEKDAY_FORMAT = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  weekday: 'short',
});

/** Whole local days from `now` to the instant; negative is in the past. */
function dayDifference(value: string, nowMs: number): number {
  const day = Date.parse(localDay(value)!);
  const today = Date.parse(localDay(new Date(nowMs).toISOString())!);

  return Math.round((day - today) / DAY_MS);
}

function relativeText(secondsAgo: number, style: TimeStyle): string | null {
  if (style === 'moment' || secondsAgo < -CLOCK_TOLERANCE_S || secondsAgo >= 3600) {
    return null;
  }

  if (secondsAgo < 60) {
    return style === 'live' ? `${Math.max(0, Math.floor(secondsAgo))} s ago` : 'Just now';
  }

  return `${Math.floor(secondsAgo / 60)} min ago`;
}

function momentText(value: string, nowMs: number, options: WhenOptions): string {
  const time = formatTime(value)!;
  const days = dayDifference(value, nowMs);

  if (days === 0) {
    return options.expected ? time : `today ${time}`;
  }

  if (days === 1) {
    return `tomorrow ${time}`;
  }

  if (days === -1) {
    return `yesterday ${time}`;
  }

  const date = formatDate(value)!;
  const weekdayAndDate = `${WEEKDAY_FORMAT.format(parseInstant(value)!)} ${date.slice(0, -5)}`;

  // Comes before the year: a plan moment keeps its hours across New Year.
  if (days > 0 && days <= 6) {
    return `${weekdayAndDate} ${time}`;
  }

  // "12 Nov 2025" for another year, "Mon 19 Jan" within this one.
  const thisYear = localDay(new Date(nowMs).toISOString())!.slice(0, 4);

  if (localDay(value)!.slice(0, 4) !== thisYear) {
    return date;
  }

  return options.withTime ? `${weekdayAndDate} ${time}` : weekdayAndDate;
}

export function formatWhen(
  value: string | null | undefined,
  nowMs: number,
  options: WhenOptions = {},
): WhenText | null {
  const instant = parseInstant(value);

  if (instant === null) {
    return null;
  }

  const full = `${WEEKDAY_FORMAT.format(instant)} ${formatDate(value)}, ${formatTime(value)}`;
  const written = (text: string) =>
    options.capital ? text.charAt(0).toUpperCase() + text.slice(1) : text;

  if (options.fullDate) {
    const text = options.expected ? `about ${full}` : full;

    return { text: written(text), full, isRelative: false };
  }

  const style = options.expected ? 'moment' : (options.style ?? 'recent');
  const relative = relativeText((nowMs - instant) / 1000, style);

  if (relative !== null) {
    return { text: written(relative), full, isRelative: true };
  }

  const moment = momentText(value!, nowMs, options);
  const text = options.expected ? `about ${moment}` : moment;

  return { text: written(text), full, isRelative: false };
}

/** A weight is always aged in days; `null` when it isn't known when it was taken. */
export function weightAge(
  measuredAt: string | null | undefined,
  nowMs: number,
  oldAfterDays = DEFAULT_OLD_AFTER_DAYS,
): WeightAge | null {
  if (parseInstant(measuredAt) === null) {
    return null;
  }

  const days = Math.max(0, -dayDifference(measuredAt!, nowMs));
  let text = `${days} days ago`;

  if (days === 0) {
    text = 'today';
  } else if (days === 1) {
    text = 'yesterday';
  }

  return { days, text, isOld: days > oldAfterDays };
}

/** `"07:00 to 08:00"` */
export function formatTimePeriod(from: string, to: string): string {
  return `${from} to ${to}`;
}

/** `"5 to 14 Jan"`, `"28 Jan to 3 Feb"`; `null` when either end is unknown. */
export function formatDayPeriod(
  from: string | null | undefined,
  to: string | null | undefined,
  nowMs: number,
): string | null {
  const first = formatDate(from);
  const last = formatDate(to);

  if (first === null || last === null) {
    return null;
  }

  const thisYear = localDay(new Date(nowMs).toISOString())!.slice(0, 4);
  const [firstDay, firstMonth, firstYear] = first.split(' ');
  const [, lastMonth, lastYear] = last.split(' ');

  if (firstYear !== lastYear || lastYear !== thisYear) {
    return `${first} to ${last}`;
  }

  const lastText = last.slice(0, -5);

  return firstMonth === lastMonth
    ? `${firstDay} to ${lastText}`
    : `${first.slice(0, -5)} to ${lastText}`;
}
