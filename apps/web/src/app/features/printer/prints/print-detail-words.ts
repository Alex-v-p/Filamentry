/** The filament, time and removal of One print (D6, "One print and all prints"). */
import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';
import { formatTime } from '../../../core/format/instant';
import { toThousandths } from '../../../core/format/decimal';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import type { PrintPageData } from './timeline';

type Schemas = components['schemas'];

type Facts = Schemas['ResultFormFacts'];

type UsageLine = Schemas['UsageLineView'];

export interface FilamentRow {
  spool: string;

  code: string | null;

  colour: string | null;

  slot: string;

  before: string;

  used: string;

  how: string;
}

const HOW: Partial<Record<UsageLine['provenance'], string>> = {
  manual: 'Entered by you',
  slicer: 'Estimated by the slicer',
  measured: 'Measured',
  historical: 'From your history',
};

const NOT_TAKEN_OFF: Record<string, string> = {
  typed: 'Entered by you, not taken off',
  slicer: 'Estimated, not taken off',
  measured: 'Measured, not taken off',
};

function grams(value: string | null | undefined): string {
  return formatGramsAmount(value, 'used') ?? 'Unknown';
}

/** A result that is counted: saved, and not waiting for anything. */
export function isConfirmed(page: PrintPageData): boolean {
  return page.attempt.confirmed_at !== null && page.attempt.waiting_because === null;
}

function spoolOf(spool: Schemas['FormLine']['spool'] | undefined) {
  return {
    spool: spool?.label ?? 'Unknown spool',
    code: spool?.code ?? null,
    colour: spool?.colour_hex ?? null,
  };
}

/** Booked grams of a confirmed print, else what the form would propose, marked as not taken off. */
export function filamentRows(page: PrintPageData, facts: Facts | undefined): FilamentRow[] {
  const lines = facts?.lines ?? [];
  const slotOf = (channel: number | null) => (channel === null ? 'Unknown' : String(channel + 1));

  if (isConfirmed(page)) {
    return page.attempt.usage_lines.map((saved) => {
      const line = lines.find((one) => one.spool?.spool_id === saved.spool_id);
      const atStart = page.slots_at_start.find((one) => one.spool?.spool_id === saved.spool_id);
      const after = saved.grams === null ? (saved.after_weigh_in_g ?? null) : null;

      return {
        ...spoolOf(line?.spool ?? atStart?.spool),
        slot: slotOf(saved.channel),
        before: grams(line?.before_g ?? atStart?.net_g),
        used: after === null ? grams(saved.grams) : `At least ${grams(after)}`,
        how:
          saved.grams === null && after === null
            ? 'Needs you'
            : (HOW[saved.provenance] ?? 'Unknown'),
      };
    });
  }

  return lines.map((line) => {
    const proposed = facts?.proposal?.lines.find(
      (one) => one.spool_id === (line.spool?.spool_id ?? null),
    );
    const value = proposed?.grams ?? line.suggested_g;
    const origin = proposed?.grams ? 'typed' : (line.origin ?? '');

    return {
      ...spoolOf(line.spool),
      slot: slotOf(line.channel),
      before: grams(line.before_g),
      used: toThousandths(value) === null ? 'Unknown' : grams(value),
      how: toThousandths(value) === null ? 'Needs you' : (NOT_TAKEN_OFF[origin] ?? 'Not taken off'),
    };
  });
}

export function costText(page: PrintPageData): string | null {
  if (page.cost === null) {
    return null;
  }

  if (page.cost_is_estimate) {
    return `Filament cost: about € ${page.cost}, from the estimate.`;
  }

  return `Filament cost: ${page.cost_is_minimum ? 'at least ' : ''}€ ${page.cost}.`;
}

export function timeNote(page: PrintPageData): string | null {
  const { attempt } = page;
  const clock = (value: string | null) => formatTime(value) ?? 'Unknown';

  if (attempt.state === 'running') {
    return page.last_seen_at ? `Last status at ${clock(page.last_seen_at)}.` : null;
  }

  const sentences: string[] = [];

  if (page.start_is === 'range') {
    sentences.push(
      `It started between ${clock(page.started_after)} and ${clock(attempt.started_at)}.`,
    );
  }

  if (!attempt.end_seen && attempt.ended_after && attempt.ended_by) {
    sentences.push(
      `It was last seen printing at ${clock(attempt.ended_after)}. It stopped somewhere before ` +
        `the report at ${clock(attempt.ended_by)}, so the exact time is unknown.`,
    );
  }

  return sentences.join(' ') || null;
}

export function printTime(page: PrintPageData): string {
  const length = formatDuration(page.duration_s);

  if (length === null) {
    return 'Unknown';
  }

  if (page.attempt.state === 'running') {
    return `${length} so far`;
  }

  return page.duration_is_minimum ? `At least ${length}` : length;
}

/** What the question before removing names. Nothing the page can't know is promised. */
export function removeText(page: PrintPageData, rows: readonly FilamentRow[]): string {
  const sentences = ['It leaves your history and your counts, and its fit no longer counts.'];

  if (isConfirmed(page)) {
    for (const row of rows) {
      if (row.used !== 'Unknown') {
        sentences.push(`${row.used} goes back on ${row.spool}, unless it was weighed since.`);
      }
    }
  }

  if (page.attempt.planned_run_id) {
    sentences.push('Its plate is open again in your plan.');
  }

  sentences.push('You can undo this right after.');

  return sentences.join(' ');
}

/** The main button of a confirmed print with open lines. */
export function openLinesButton(page: PrintPageData, rows: readonly FilamentRow[]): string {
  const open = rows.filter((row) => row.how === 'Needs you');

  return open.length === 1 ? `Enter grams for ${open[0].spool}` : 'Finish the grams';
}
