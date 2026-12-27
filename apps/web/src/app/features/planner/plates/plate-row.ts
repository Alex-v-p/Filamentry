/**
 * A row of "Plates in order" (boards K55, K56 and K61). `plateRow` makes one from a row of the
 * server; every word in it follows from what the server says.
 */
import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';
import { timeText } from '../text/tentative';
import { formatWhen } from '../../../shared/ui/numbers/times';
import type { PlanRow } from '../data/plan-types';
import { rowStatusView, type RowStatus, type RowStatusView } from '../text/row-status';
import { gramsUp } from './whole-grams';

export type ServerRow = components['schemas']['PlanRowView'] &
  Partial<Pick<components['schemas']['AcceptedRowView'], 'short'>>;

type SpoolInPlan = components['schemas']['SpoolInPlan'];

/** With `server` the table can draw tags, colours and menus; without it only the plain cells. */
export type PlateRow = PlanRow & { server?: ServerRow };

export type RowAction = 'fix' | 'weigh' | 'confirm' | 'add_file';

export const ACTION_WORDS: Record<RowAction, string> = {
  fix: 'Fix',
  weigh: 'Weigh',
  confirm: 'Confirm',
  add_file: 'Add file',
};

export function spoolName(spool: SpoolInPlan): string {
  return spool.code ? `${spool.label} ${spool.code}` : spool.label;
}

/** "03 Rails, copy 2". */
export function plateName(plate: components['schemas']['PlateView']): string {
  const name = [plate.number, plate.name ?? 'Unknown plate'].filter(Boolean).join(' ');

  return plate.has_copies ? `${name}, copy ${plate.copy_number}` : name;
}

/** Reserved and needed grams are whole (D5, "Rounding"). */
function wholeGrams(value: string): string {
  return gramsUp(value) ?? 'Unknown';
}

/** Statuses of a print that is over: what it didn't use is released. */
const RELEASED = new Set(['finished', 'partly_good', 'failed', 'cancelled']);

/** The words and colour of the status column. */
export function statusView(row: PlateRow): RowStatusView {
  const server = row.server;
  const short = server?.left_out?.short_g ?? server?.short?.short_g;

  if (server?.status === 'too_little_filament' && !short && row.status.code === 'short') {
    return {
      words: `Too little filament on ${row.status.spool}`,
      kind: 'bad',
      icon: 'warn',
    };
  }

  return rowStatusView(row.status);
}

export function rowStatus(row: ServerRow): RowStatus {
  const out = row.left_out;
  const spool = out?.spool ?? row.short?.spool ?? row.lines[0]?.spool;
  const spoolText = spool ? spoolName(spool) : 'The spool';

  switch (row.status) {
    case 'partly_good':
      return { code: 'partly_good', good: row.good_pieces ?? 0, of: row.pieces ?? 0 };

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
      return { code: 'waits_for_weight', spool: spoolText };

    case 'spool_in_use':
      return { code: 'spool_in_use', spool: spoolText };

    case 'no_spool':
      return {
        code: 'no_spool',
        colour: out?.colour_name ?? row.lines[0]?.colour_name ?? 'matching',
      };

    case 'deadline':
      return { code: 'misses_deadline' };

    case 'too_little_filament': {
      const short = out?.short_g ?? row.short?.short_g;

      return {
        code: 'short',
        spool: spoolText,
        // Unknown is not a number, never 0: `statusView` words it without one.
        grams: short ? Number(gramsUp(short)?.replace(' g', '') ?? Number.NaN) : Number.NaN,
        atLeast: out?.at_least ?? row.short?.at_least ?? false,
      };
    }

    case 'waits_for_plate':
      return { code: 'plate_not_planned', plate: out?.waits_for?.number ?? 'A plate' };

    case 'waits_for_fit':
      return {
        code: 'waits_for_fit',
        plates: row.waits_for_fit_of ? [row.waits_for_fit_of.number ?? 'a plate'] : [],
      };

    default:
      return { code: row.status };
  }
}

export function plateRow(server: ServerRow): PlateRow {
  const line = server.lines[0];

  return {
    runId: server.plate.run_id,
    plateNumber: server.plate.number,
    plateName: server.plate.name,
    spoolName: line?.spool ? spoolName(line.spool) : null,
    slot: line?.slot ?? null,
    reserveG: line?.reserved_g ?? null,
    printSeconds: server.duration_s,
    startAt: server.times.starts_at,
    endsAt: server.times.ends_at,
    status: rowStatus(server),
    server,
  };
}

/** What the column "Reserve" says, one line per colour. */
export function reserveLines(row: PlateRow): string[] {
  const server = row.server;

  if (!server) {
    return [row.reserveG === null ? 'Unknown' : wholeGrams(row.reserveG)];
  }

  if (server.status === 'left_out_by_you') {
    return ['None'];
  }

  const lines = server.lines.map((line) => {
    if (line.reserved_g === null) {
      if (server.left_out && line.needed_g !== null) {
        return `${wholeGrams(line.needed_g)} needed`;
      }

      // Nothing is reserved. "Unknown" only where nobody knows what the plate needs.
      const isKnown = line.estimate_g !== null || line.needed_g !== null;

      return RELEASED.has(server.status) || isKnown ? 'None' : 'Unknown';
    }

    const grams = wholeGrams(line.reserved_g);

    if (line.grams_unknown) {
      return `${grams}, grams unknown`;
    }

    if (server.is_placeholder || line.estimate_state === 'old') {
      return `${grams}, old estimate`;
    }

    return line.estimate_state === 'not_confirmed' ? `${grams}, not confirmed` : grams;
  });

  if (lines.length === 0) {
    if (RELEASED.has(server.status)) {
      return ['None'];
    }

    return [
      server.left_out?.needed_g ? `${wholeGrams(server.left_out.needed_g)} needed` : 'Unknown',
    ];
  }

  return server.waste_missing ? [...lines, 'without colour-change waste'] : lines;
}

export function durationText(row: PlateRow): string {
  return formatDuration(row.printSeconds) ?? 'Unknown';
}

/** A left-out plate has no times at all; an unknown time of a planned one says so. */
export function timeCell(row: PlateRow, which: 'start' | 'end', nowMs: number): string {
  if (row.server?.left_out || row.server?.status === 'left_out_by_you') {
    return '';
  }

  const at = which === 'start' ? row.startAt : row.endsAt;
  const tentative =
    which === 'start' ? row.server?.times.start_is_tentative : row.server?.times.end_is_tentative;
  const shown = formatWhen(at, nowMs, { withTime: true, style: 'moment' })?.text ?? null;

  return timeText(shown, tentative ?? false, which === 'start' ? 'sentence' : 'end');
}

/** The tags beside the name. */
export function rowTags(row: PlateRow): string[] {
  const server = row.server;

  if (!server) {
    return [];
  }

  const tries = ['Second try', 'Third try'];

  return [
    server.plate.try_number > 1
      ? (tries[server.plate.try_number - 2] ?? `Try ${server.plate.try_number}`)
      : null,
    server.is_pinned ? 'Pinned' : null,
    server.is_optional ? 'Optional' : null,
    server.overnight === 'never' ? 'Never overnight' : null,
    server.overnight === 'always' ? 'May print at night' : null,
    server.shape_not_checked ? 'Shape not checked' : null,
    server.plate.is_demo ? 'Demo' : null,
  ].filter((tag): tag is string => tag !== null);
}

/** The one button of a row (board K61). Null: the row has none. */
export function rowAction(row: PlateRow): RowAction | null {
  switch (row.server?.status) {
    case 'to_confirm':
      return 'confirm';

    case 'too_little_filament':
    case 'no_spool':
      return 'fix';

    case 'spool_not_weighed':
      return 'weigh';

    // "Enter" and "Check" wait for a way to open a plate's figures from here.
    case 'no_estimate':
    case 'waits_for_slice':
    case 'needs_new_slice':
    case 'old_estimate':
      return 'add_file';

    default:
      return null;
  }
}
