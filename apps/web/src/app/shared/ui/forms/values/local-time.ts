import { DISPLAY_TIME_ZONE } from '../../../../core/format/instant';

/** A local calendar day, `YYYY-MM-DD`. */
export type LocalDay = string;

/** A local wall time, `HH:MM`. As an end, `24:00` is the midnight after the day. */
export type LocalTime = string;

export interface LocalMoment {
  day: LocalDay;
  time: LocalTime;
}

export type ResolvedTime =
  | { exists: true; instant: string }
  /** The clock jumped from `jumpFrom` to `jumpTo` and skipped this time. */
  | { exists: false; jumpFrom: LocalTime; jumpTo: LocalTime; jumpInstant: string };

const MINUTE_MS = 60_000;
const DAY_MS = 86_400_000;

const formats = new Map<string, Intl.DateTimeFormat>();

export function addDays(day: LocalDay, count: number): LocalDay {
  return new Date(Date.parse(day) + count * DAY_MS).toISOString().slice(0, 10);
}

/** 0 is Monday. */
export function weekday(day: LocalDay): number {
  return (new Date(day).getUTCDay() + 6) % 7;
}

export function daysBetween(from: LocalDay, to: LocalDay): number {
  return Math.round((Date.parse(to) - Date.parse(from)) / DAY_MS);
}

/** `null` for a day that isn't on the calendar, such as 31 February. */
export function toLocalDay(year: number, month: number, date: number): LocalDay | null {
  const parts = [String(year).padStart(4, '0'), pad(month), pad(date)];
  const day = parts.join('-');
  const parsed = new Date(`${day}T00:00:00Z`);
  const isReal = !Number.isNaN(parsed.getTime()) && parsed.toISOString().startsWith(day);

  return isReal ? day : null;
}

export function minutesOf(time: LocalTime): number {
  const [hours, minutes] = time.split(':').map(Number);

  return hours * 60 + minutes;
}

export function timeOfMinutes(minutes: number): LocalTime {
  return `${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`;
}

/** What the clock on the owner's wall shows at an instant. */
export function localMoment(instantMs: number, timeZone = DISPLAY_TIME_ZONE): LocalMoment {
  const wall = new Date(instantMs + offsetMs(instantMs, timeZone)).toISOString();

  return { day: wall.slice(0, 10), time: wall.slice(11, 16) };
}

/**
 * The UTC instant of a local time. When the clock goes back a time happens twice and the first
 * one is used; when it goes forward the skipped times don't exist.
 */
export function resolveLocalTime(
  day: LocalDay,
  time: LocalTime,
  timeZone = DISPLAY_TIME_ZONE,
): ResolvedTime {
  const wallMs = Date.parse(day) + minutesOf(time) * MINUTE_MS;
  const offsetBefore = offsetMs(wallMs - DAY_MS, timeZone);
  const offsetAfter = offsetMs(wallMs + DAY_MS, timeZone);

  // Before a change the old offset holds, so trying it first gives the first of two moments.
  for (const offset of [offsetBefore, offsetAfter]) {
    const instantMs = wallMs - offset;

    if (offsetMs(instantMs, timeZone) === offset) {
      return { exists: true, instant: new Date(instantMs).toISOString() };
    }
  }

  const jumpMs = findJump(wallMs - DAY_MS, wallMs + DAY_MS, timeZone);

  return {
    exists: false,
    jumpFrom: new Date(jumpMs + offsetBefore).toISOString().slice(11, 16),
    jumpTo: new Date(jumpMs + offsetAfter).toISOString().slice(11, 16),
    jumpInstant: new Date(jumpMs).toISOString(),
  };
}

/** Why a time can't be used on that day, or `null`. */
export function missingTimeProblem(
  day: LocalDay,
  time: LocalTime,
  timeZone = DISPLAY_TIME_ZONE,
): string | null {
  const resolved = resolveLocalTime(day, time, timeZone);

  if (resolved.exists) {
    return null;
  }

  const { jumpFrom, jumpTo } = resolved;

  return (
    `This time doesn’t exist. The clock goes from ${jumpFrom} to ${jumpTo}. ` +
    `Choose ${jumpTo} or later.`
  );
}

/** The first minute with the later offset. */
function findJump(fromMs: number, toMs: number, timeZone: string): number {
  const offsetBefore = offsetMs(fromMs, timeZone);
  let before = fromMs / MINUTE_MS;
  let after = toMs / MINUTE_MS;

  while (after - before > 1) {
    const middle = Math.floor((before + after) / 2);

    if (offsetMs(middle * MINUTE_MS, timeZone) === offsetBefore) {
      before = middle;
    } else {
      after = middle;
    }
  }

  return after * MINUTE_MS;
}

/** Local time minus UTC, in whole minutes. */
function offsetMs(instantMs: number, timeZone: string): number {
  const parts = Object.fromEntries(
    zoneFormat(timeZone)
      .formatToParts(instantMs)
      .map((part) => [part.type, Number(part.value)]),
  );
  const wallMs = Date.UTC(
    parts['year'],
    parts['month'] - 1,
    parts['day'],
    parts['hour'],
    parts['minute'],
  );

  return wallMs - Math.floor(instantMs / MINUTE_MS) * MINUTE_MS;
}

function zoneFormat(timeZone: string): Intl.DateTimeFormat {
  let format = formats.get(timeZone);

  if (!format) {
    format = new Intl.DateTimeFormat('en-GB', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    });
    formats.set(timeZone, format);
  }

  return format;
}

function pad(value: number): string {
  return String(value).padStart(2, '0');
}
