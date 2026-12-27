/** How the rules, fit, nights, versions and start-now pages write what the server says. */
import type { components } from '../../../core/api/generated/api';
import { formatPrintTime } from '../../../shared/ui/numbers/units';
import { formatWhen } from '../../../shared/ui/numbers/times';
import { inject } from '@angular/core';
import { timeText } from '../text/tentative';
import { PlannerClock } from './planner-clock';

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
  const plannerClock = inject(PlannerClock);

  plannerClock.ask();

  return (value, isTentative = false) => {
    const written = formatWhen(value, plannerClock.now(), { style: 'moment', withTime: true });

    return timeText(written?.text ?? null, isTentative, 'sentence');
  };
}

export { swapHours, timelineBars } from '../data/timeline-data';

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
