/** A calculated plan as the day timeline and "When you're needed" take it. */
import { loadLines, stepText } from '../text/visit-text';
import type { components } from '../../../core/api/generated/api';
import type { AcceptedRow, DayView, PlateView, VisitView } from './page-types';
import type { SwapHours, TimelineBar, Visit } from './plan-types';

type PlannedRow = components['schemas']['PlanRowView'];

export function plateLabel(plate: PlateView): string {
  return [plate.number, plate.name].filter(Boolean).join(' ') || 'Unknown plate';
}

/** Prints without a start, such as those left out, have no bar. */
export function timelineBars(rows: readonly PlannedRow[]): TimelineBar[] {
  return rows.flatMap((row) => {
    const { starts_at: startAt, ends_at: endsAt } = row.times;

    if (startAt === null || row.status === 'left_out_by_you') {
      return [];
    }

    const [line] = row.lines;

    return [
      {
        runId: row.plate.run_id,
        label: plateLabel(row.plate),
        number: row.plate.number,
        colourHex: line?.spool?.colour_hex ?? line?.colour_hex ?? null,
        colourName: line?.colour_name ?? null,
        startAt,
        endsAt,
        waitsForFit: row.waits_for_fit_of !== null,
        isFinished: row.status === 'finished',
        isFailed: row.status === 'failed',
        startIsTentative: row.times.start_is_tentative,
        endIsTentative: row.times.end_is_tentative,
      },
    ];
  });
}

/** A repeat stands in the plan and its new slice isn't in yet (board K24.44). */
export function waitsForNewSlice(rows: readonly AcceptedRow[]): boolean {
  // Not `is_placeholder`: that stays with the accepted plan, also once the slice is in.
  return rows.some((row) => row.status === 'waits_for_slice');
}

export function swapHours(days: readonly DayView[]): SwapHours[] {
  return days.flatMap((day) =>
    day.swap_hours.map((span) => ({ startAt: span.from_at, endAt: span.until_at })),
  );
}

export function visitLines(visits: readonly VisitView[], outsidePrint: string | null): Visit[] {
  const steps = visits.flatMap((visit) => visit.steps);

  return steps.map((step, index) => ({
    at: step.at,
    tentative: step.is_tentative,
    steps: [stepText(step, index === 0 ? outsidePrint : null)],
    loads: loadLines(step),
    fitCheck: step.checks_fit_of !== null,
  }));
}
