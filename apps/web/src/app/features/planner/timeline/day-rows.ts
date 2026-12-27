/**
 * The layout of the day timeline: one row per local day, as wide as the day is long, so a day of a
 * clock change has 23 or 25 hours.
 */
import { localDay } from '../../../core/format/instant';
import { addDays, daysBetween, resolveLocalTime } from '../../../shared/ui/forms/values/local-time';
import type { SwapHours, TimelineBar } from '../data/plan-types';

const HOUR_MS = 3_600_000;

export const DAYS_SHOWN = 7;

export interface Span {
  left: number;
  width: number;
}

export interface Piece extends Span {
  bar: TimelineBar;

  /** It goes on from the row before, or into the next one. */
  cutStart: boolean;
  cutEnd: boolean;
}

export interface DayRow {
  day: string;

  /** How long the row is, in hours: 24, or 23 or 25 at a clock change. */
  hours: number;

  /** In percent of the longest row. */
  width: number;

  swap: Span[];

  pieces: Piece[];

  now: number | null;
}

/** The instant the local day begins. */
function midnight(day: string): number {
  const resolved = resolveLocalTime(day, '00:00');

  return Date.parse(resolved.exists ? resolved.instant : resolved.jumpInstant);
}

export function dayRows(
  bars: readonly TimelineBar[],
  hours: readonly SwapHours[],
  nowAt: string | null,
): DayRow[] {
  const moments = [
    ...bars.flatMap((bar) => [bar.startAt, bar.endsAt]),
    ...hours.map((span) => span.startAt),
  ];
  const days = moments.flatMap((moment) => localDay(moment) ?? []).sort();
  const first = days[0];
  const last = days.at(-1);

  if (first === undefined || last === undefined) {
    return [];
  }

  const rows = Array.from({ length: daysBetween(first, last) + 1 }, (_, index) =>
    dayRow(addDays(first, index), bars, hours, nowAt),
  );
  const longest = Math.max(...rows.map((row) => row.hours));

  return rows.map((row) => ({ ...row, width: (row.hours / longest) * 100 }));
}

/** A long plan shows a week from today until the rest is asked for. */
export function weekFrom(rows: readonly DayRow[], nowAt: string | null): readonly DayRow[] {
  const today = localDay(nowAt);
  const found = rows.findIndex((row) => row.day === today);
  const from = Math.max(0, Math.min(found, rows.length - DAYS_SHOWN));

  return rows.slice(from, from + DAYS_SHOWN);
}

function dayRow(
  day: string,
  bars: readonly TimelineBar[],
  hours: readonly SwapHours[],
  nowAt: string | null,
): DayRow {
  const start = midnight(day);
  const end = midnight(addDays(day, 1));

  const spanOf = (from: number, until: number): Span => ({
    left: ((from - start) / (end - start)) * 100,
    width: ((until - from) / (end - start)) * 100,
  });

  const within = (from: string, until: string): Span | null => {
    const begin = Math.max(Date.parse(from), start);
    const stop = Math.min(Date.parse(until), end);

    return begin < stop ? spanOf(begin, stop) : null;
  };

  const pieces = bars.flatMap((bar) => {
    // A print without a known end is drawn as long as the next hour, open to the right.
    const until = bar.endsAt ?? new Date(Date.parse(bar.startAt) + HOUR_MS).toISOString();
    const span = within(bar.startAt, until);

    if (!span) {
      return [];
    }

    return [
      {
        ...span,
        bar,
        cutStart: Date.parse(bar.startAt) < start,
        cutEnd: bar.endsAt === null || Date.parse(until) > end,
      },
    ];
  });

  const now = nowAt === null ? Number.NaN : Date.parse(nowAt);

  return {
    day,
    hours: (end - start) / HOUR_MS,
    width: 100,
    swap: hours.flatMap((span) => within(span.startAt, span.endAt) ?? []),
    pieces,
    now: now >= start && now < end ? spanOf(start, now).width : null,
  };
}

// About the width of a letter in a bar, and of its padding.
const LETTER_PX = 7.5;
const PADDING_PX = 18;
const ICON_PX = 18;

/** The name when it fits, else the number, else nothing. It is never cut off. */
export function barText(piece: Piece, trackPx: number): string {
  const room = (piece.width / 100) * trackPx - PADDING_PX;
  const icon = piece.bar.waitsForFit || piece.bar.isFinished || piece.bar.isFailed ? ICON_PX : 0;
  const fits = (text: string) => text.length * LETTER_PX + icon <= room;

  if (fits(piece.bar.label)) {
    return piece.bar.label;
  }

  const number = piece.bar.number;

  return number && fits(number) ? number : '';
}
