/** How the rules, fit, nights, versions and start-now pages write what the server says. */
import { Clock } from '../../../core/format/clock';
import { ServerClock } from '../../../core/format/server-clock';
import type { components } from '../../../core/api/generated/api';
import { formatPrintTime } from '../../../shared/ui/numbers/units';
import { formatWhen } from '../../../shared/ui/numbers/times';
import { computed, inject } from '@angular/core';
import type { SwapHours, TimelineBar } from '../data/plan-types';
import { timeText } from '../text/tentative';

export type PlateView = components['schemas']['PlateView'];

export type PlanRowView = components['schemas']['PlanRowView'];

export type DayView = components['schemas']['DayView'];

/** `"01 Clip and sleeve tests"` */
export function plateName(plate: PlateView): string {
  const name = plate.name ?? 'Unknown plate';

  return plate.number === null ? name : `${plate.number} ${name}`;
}

export function durationText(seconds: number | null): string {
  return formatPrintTime(seconds) ?? 'Unknown';
}

export function gramsWords(grams: string | null): string {
  return grams === null ? 'Unknown' : `${Number(grams)} g`;
}

/** A moment of a plan, as of now on the planner's clock. Call in an injection context. */
export function createWhen(): (value: string | null, isTentative?: boolean) => string {
  const clock = inject(Clock);
  const serverClock = inject(ServerClock);
  const now = computed(() => clock.now() + serverClock.offsetMs());

  return (value, isTentative = false) => {
    const written = formatWhen(value, now(), { style: 'moment', withTime: true });

    return timeText(written?.text ?? null, isTentative, 'sentence');
  };
}

export function timelineBars(rows: readonly PlanRowView[]): TimelineBar[] {
  return rows.flatMap((row) =>
    row.times.starts_at === null
      ? []
      : [
          {
            runId: row.plate.run_id,
            label: plateName(row.plate),
            colourHex: row.lines[0]?.colour_hex ?? null,
            startAt: row.times.starts_at,
            endsAt: row.times.ends_at,
            waitsForFit: row.waits_for_fit_of !== null,
            isFinished: row.status === 'finished',
          },
        ],
  );
}

export function swapHours(days: readonly DayView[]): SwapHours[] {
  return days.flatMap((day) =>
    day.swap_hours.map((span) => ({ startAt: span.from_at, endAt: span.until_at })),
  );
}

/** The sentence of a timeline: every bar in words. */
export function timelineWords(
  rows: readonly PlanRowView[],
  when: (value: string | null, isTentative?: boolean) => string,
): string {
  return rows
    .filter((row) => row.times.starts_at !== null)
    .map(
      (row) =>
        `${plateName(row.plate)}, ${when(row.times.starts_at, row.times.start_is_tentative)} to ` +
        `${when(row.times.ends_at, row.times.end_is_tentative)}.`,
    )
    .join(' ');
}
