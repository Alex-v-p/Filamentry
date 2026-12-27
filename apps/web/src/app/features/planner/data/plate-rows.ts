/** The server's rows of "Plates in order", as the table takes them. */
import type { RowStatus } from '../text/row-status';
import type { AcceptedRow } from './page-types';
import type { PlanLine, PlanRow } from './plan-types';

export function planRow(row: AcceptedRow): PlanRow {
  const [line] = row.lines;

  return {
    runId: row.plate.run_id,
    plateNumber: row.plate.number,
    plateName: row.plate.name,
    spoolName: line?.spool?.label ?? null,
    slot: line?.slot ?? null,
    reserveG: line?.reserved_g ?? null,
    neededG: line?.needed_g ?? row.left_out?.needed_g ?? null,
    lines: row.lines.map(planLine),
    isPlaceholder: row.is_placeholder,
    startIsTentative: row.times.start_is_tentative,
    endIsTentative: row.times.end_is_tentative,
    printSeconds: row.duration_s,
    startAt: row.times.starts_at,
    endsAt: row.times.ends_at,
    status: rowStatus(row),
  };
}

function planLine(line: AcceptedRow['lines'][number]): PlanLine {
  return {
    channel: line.channel,
    colourName: line.colour_name,
    spoolName: line.spool?.label ?? null,
    slot: line.slot,
    reservedG: line.reserved_g,
    neededG: line.needed_g,
    gramsUnknown: line.grams_unknown,
  };
}

function rowStatus(row: AcceptedRow): RowStatus {
  const [line] = row.lines;
  const spool = row.left_out?.spool?.label ?? line?.spool?.label ?? 'A spool';

  switch (row.status) {
    case 'partly_good':
      // The server always sends both numbers with this status.
      return { code: 'partly_good', good: row.good_pieces!, of: row.pieces! };
    case 'printing':
      return { code: 'printing', percent: row.progress_pct };
    case 'waits_for_slice':
      return { code: 'waiting_for_slice' };
    case 'needs_new_slice':
      return { code: 'needs_slice' };
    case 'spool_not_weighed':
      return { code: 'waits_for_weight', spool };
    case 'spool_in_use':
      return { code: 'spool_in_use', spool };
    case 'no_spool':
      return {
        code: 'no_spool',
        colour: row.left_out?.colour_name ?? line?.colour_name ?? 'matching',
      };
    case 'deadline':
      return { code: 'misses_deadline' };
    case 'too_little_filament': {
      // Null: the server can't tell how much is missing.
      const shortG = row.short?.short_g ?? row.left_out?.short_g ?? null;

      return {
        code: 'short',
        spool: row.short?.spool.label ?? spool,
        grams: shortG === null ? null : Number(shortG),
        atLeast: row.short?.at_least ?? row.left_out?.at_least ?? false,
      };
    }
    case 'waits_for_plate':
      return { code: 'plate_not_planned', plate: row.left_out?.waits_for?.number ?? 'A plate' };
    case 'waits_for_fit':
      return {
        code: 'waits_for_fit',
        plates: row.waits_for_fit_of?.number ? [row.waits_for_fit_of.number] : [],
      };
    default:
      return { code: row.status };
  }
}
