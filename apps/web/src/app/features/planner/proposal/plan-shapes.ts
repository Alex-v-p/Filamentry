/**
 * Hands the server's rows, days and visits to the timeline, the visit list and the plates table,
 * which other parts of the planner draw.
 */
import type { components } from '../../../core/api/generated/api';
import { sumGrams } from '../../../core/format/grams';
import { formatTime } from '../../../core/format/instant';
import type { PlanRow, SwapHours, TimelineBar, Visit } from '../data/plan-types';
import type { RowStatus } from '../text/row-status';
import { slotLine } from '../text/slot-line';
import { timeText } from '../text/tentative';
import { plateName, spoolName } from './words';

type Row = components['schemas']['PlanRowView'];

type Step = components['schemas']['VisitStepView'];

type Line = components['schemas']['PlannedLineView'];

export function planRows(rows: readonly Row[]): PlanRow[] {
  return rows.map((row) => ({
    runId: row.plate.run_id,
    plateNumber: row.plate.number,
    plateName: row.plate.name,
    spoolName:
      row.lines.flatMap((line) => (line.spool ? [spoolName(line.spool)] : [])).join(', ') || null,
    slot: row.lines[0]?.slot ?? null,
    reserveG: reserveOf(row),
    printSeconds: row.duration_s,
    startAt: row.times.starts_at,
    endsAt: row.times.ends_at,
    status: statusOf(row),
  }));
}

export function timelineBars(rows: readonly Row[]): TimelineBar[] {
  return rows.flatMap((row) => {
    const { starts_at: startAt, ends_at: endsAt } = row.times;

    if (startAt === null) {
      return [];
    }

    return {
      runId: row.plate.run_id,
      label: row.plate.name ?? row.plate.number ?? '',
      colourHex: row.lines[0]?.spool?.colour_hex ?? row.lines[0]?.colour_hex ?? null,
      startAt,
      endsAt,
      waitsForFit: row.waits_for_fit_of !== null,
      isFinished: row.status === 'finished',
    };
  });
}

export function swapHours(days: readonly components['schemas']['DayView'][]): SwapHours[] {
  return days.flatMap((day) =>
    day.swap_hours.map((span) => ({ startAt: span.from_at, endAt: span.until_at })),
  );
}

export function visitList(visits: readonly components['schemas']['VisitView'][]): Visit[] {
  return visits.map((visit) => ({
    at: visit.steps[0]?.at ?? visit.window_start_at,
    steps: visit.steps.map(stepText),
  }));
}

function stepText(step: Step): string {
  const does = [
    step.takes_off ? `take off ${plateName(step.takes_off)}` : null,
    step.checks_fit_of ? `check the fit of ${plateName(step.checks_fit_of)}` : null,
    step.starts ? `start ${plateName(step.starts)}` : null,
    ...step.lines.map(slotText),
  ].filter((part): part is string => part !== null);

  return `${timeText(formatTime(step.at), step.is_tentative, 'sentence')}: ${does.join(', ')}`;
}

function slotText(line: Line): string | null {
  if (line.slot_is_loaded || line.slot === null || line.spool === null) {
    return null;
  }

  const spool = spoolName(line.spool);

  if (line.takes_out) {
    return slotLine({ code: 'taken', spool, slot: line.slot, takeOut: spoolName(line.takes_out) });
  }

  return slotLine({ code: line.slot_is_unknown ? 'unknown' : 'empty', spool, slot: line.slot });
}

// Colours of a plain .gcode are never added together.
function reserveOf(row: Row): string | null {
  // Without lines nothing is known about the grams: a sum over none would read as 0.
  if (row.lines.length === 0 || (row.lines.length > 1 && row.waste_missing)) {
    return null;
  }

  const total = sumGrams(row.lines.map((line) => line.reserved_g));

  return total.unknownCount > 0 ? null : total.known;
}

function statusOf(row: Row): RowStatus {
  const spool = row.left_out?.spool?.label ?? 'The spool';

  switch (row.status) {
    case 'partly_good':
      return row.good_pieces === null || row.pieces === null
        ? { code: 'finished' }
        : { code: 'partly_good', good: row.good_pieces, of: row.pieces };
    case 'printing':
      return {
        code: 'printing',
        percent: row.progress_pct === null ? null : Math.floor(row.progress_pct),
      };
    case 'waits_for_slice':
      return { code: 'waiting_for_slice' };
    case 'needs_new_slice':
      return { code: 'needs_slice' };
    case 'spool_not_weighed':
      return { code: 'waits_for_weight', spool };
    case 'spool_in_use':
      return { code: 'spool_in_use', spool };
    case 'no_spool':
      return { code: 'no_spool', colour: row.left_out?.colour_name ?? 'matching' };
    case 'deadline':
      return { code: 'misses_deadline' };
    case 'too_little_filament':
      return row.left_out?.short_g
        ? {
            code: 'short',
            spool,
            grams: Math.ceil(Number(row.left_out.short_g)),
            atLeast: row.left_out.at_least,
          }
        : { code: 'no_spool', colour: row.left_out?.colour_name ?? 'matching' };
    case 'waits_for_plate': {
      const before = row.left_out?.waits_for;

      return { code: 'plate_not_planned', plate: before ? plateName(before) : 'Another plate' };
    }
    case 'waits_for_fit':
      return {
        code: 'waits_for_fit',
        plates: row.waits_for_fit_of ? [plateName(row.waits_for_fit_of)] : [],
      };
    default:
      return { code: row.status };
  }
}
