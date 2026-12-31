/** The filament, time and removal of One print (D6, "One print and all prints"). */
import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';
import { formatTime } from '../../../core/format/instant';
import { toThousandths } from '../../../core/format/decimal';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import { printCostText } from '../../../shared/prints/print-cost';
import { printGramsText } from '../../../shared/prints/result-form/print-grams';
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

  /** Only with several filaments: the page has the total under the list. */
  cost: string | null;
}

const HOW: Partial<Record<UsageLine['provenance'], string>> = {
  manual: 'Entered by you',
  slicer: 'Estimated by the slicer',
  measured: 'Measured',
  historical: 'From your history',
};

const NOT_TAKEN_OFF: Record<string, string> = {
  manual: 'Entered by you, not taken off',
  typed: 'Entered by you, not taken off',
  slicer: 'Estimated, not taken off',
  measured: 'Measured, not taken off',
};

function grams(value: string | null | undefined): string {
  return formatGramsAmount(value, 'used') ?? 'Unknown';
}

/** The running page already has the pieces, current estimates and slot labels. */
export function donePreview({ attempt, slots_at_start }: PrintPageData): string {
  const count = attempt.contents.reduce((sum, part) => sum + part.copies, 0);
  const pieces = count ? [count === 1 ? '1 good piece' : count + ' good pieces'] : [];
  const usage = (attempt.suggested_lines ?? []).map((line) => {
    const spool = slots_at_start.find((slot) => slot.spool?.spool_id === line.spool_id)?.spool;
    const value = line.suggested_g ?? (line.estimate_stale ? null : line.estimate_g);
    const estimated =
      line.suggested_g == null || !['manual', 'measured'].includes(line.provenance ?? '');
    const amount =
      value == null ? 'Grams unknown' : (estimated ? '≈' : '') + printGramsText(value) + ' g';

    return amount + ' · ' + (spool?.label ?? 'Unknown spool');
  });

  return [...pieces, ...(usage.length ? usage : ['Grams unknown'])].join(' · ');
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

/** Null for a print of one filament, or while the print has no cost lines. */
function lineCost(
  page: PrintPageData,
  spoolId: string | null,
  channel: number | null,
): string | null {
  if (page.cost_lines.length < 2) {
    return null;
  }

  const line = page.cost_lines.find(
    (one) => (one.spool?.spool_id ?? null) === spoolId && one.channel === channel,
  );

  return line ? `Cost ${printCostText(line.cost, line.is_minimum)}` : null;
}

/** Booked grams of a confirmed print, else what the form would propose, marked as not taken off. */
export function filamentRows(page: PrintPageData, facts: Facts | undefined): FilamentRow[] {
  const lines = facts?.lines ?? [];
  // The API counts slots from 1, as the filament pages show them.
  const slotOf = (channel: number | null) => (channel === null ? 'Unknown' : String(channel));

  if (isConfirmed(page)) {
    const savedLines = page.attempt.usage_lines.filter(
      (line) =>
        line.spool_id !== null ||
        line.channel !== null ||
        line.provenance === 'manual' ||
        toThousandths(line.grams) !== 0n,
    );

    return savedLines.map((saved) => {
      const line = lines.find(
        (one) => (one.spool?.spool_id ?? null) === saved.spool_id && one.channel === saved.channel,
      );
      const atStart = page.slots_at_start.find((one) => one.spool?.spool_id === saved.spool_id);
      const after =
        saved.grams === null && (toThousandths(saved.after_weigh_in_g) ?? 0n) > 0n
          ? saved.after_weigh_in_g
          : null;

      return {
        ...spoolOf(line?.spool ?? atStart?.spool),
        slot: slotOf(saved.channel),
        before: grams(line?.before_g ?? atStart?.net_g),
        used:
          after !== null
            ? `At least ${grams(after)}`
            : (saved.grams != null && saved.provenance === 'slicer' ? '≈' : '') +
              grams(saved.grams),
        how:
          saved.grams === null && after === null
            ? 'Needs you'
            : (HOW[saved.provenance] ?? 'Unknown'),
        cost: lineCost(page, saved.spool_id, saved.channel),
      };
    });
  }

  // Each proposed line is used once: two unknown spools differ only in their slot.
  const proposals = [...(facts?.proposal?.lines ?? [])];

  return lines.map((line) => {
    const index = proposals.findIndex(
      (one) => one.spool_id === (line.spool?.spool_id ?? null) && one.channel === line.channel,
    );
    const proposed = index < 0 ? null : proposals.splice(index, 1)[0];
    const isProposed = !!proposed && proposed.grams !== null;
    const value = isProposed ? proposed.grams : line.suggested_g;
    const origin = (isProposed ? proposed.provenance : line.origin) ?? '';
    const isKnown = toThousandths(value) !== null;

    return {
      ...spoolOf(line.spool),
      slot: slotOf(line.channel),
      before: grams(line.before_g),
      used: isKnown ? (origin === 'slicer' ? '≈' : '') + grams(value) : 'Unknown',
      how: isKnown ? (NOT_TAKEN_OFF[origin] ?? 'Not taken off') : 'Needs you',
      cost: lineCost(page, line.spool?.spool_id ?? null, line.channel),
    };
  });
}

/**
 * D6's note, while a line of a file with several colours still has the slicer's figure. The API
 * says this only for lines that aren't saved yet.
 */
export function wasteText(page: PrintPageData, facts: Facts | undefined): string | null {
  if (isConfirmed(page) || page.attempt.removed_at) {
    return null;
  }

  const lines = facts?.lines ?? [];
  const isMissing = filamentRows(page, facts).some(
    (row, index) => row.how === 'Estimated, not taken off' && lines[index].waste_missing,
  );

  if (!isMissing) {
    return null;
  }

  const names = lines.flatMap((line) => (line.spool ? [line.spool.label] : []));
  const list = names.join(', ').replace(/, ([^,]*)$/, ' and $1');

  return `The print probably used more than these amounts. Weigh ${list} to know how much.`;
}

export function costText(page: PrintPageData): string | null {
  if (page.cost_lines.length === 0) {
    return null;
  }

  const cost = printCostText(page.cost_exact, page.cost_is_minimum);
  const isFromEstimate = page.cost_is_estimate && cost !== 'Unknown';

  return `Filament cost: ${cost}${isFromEstimate ? ', from the estimate' : ''}.`;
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

/** What the question before removing names, as the server worked it out. */
export function removeText(page: PrintPageData): string {
  const sentences = ['It leaves your history and your counts, and its fit no longer counts.'];
  const { removal } = page;

  for (const { spool, grams: returned } of removal?.returned ?? []) {
    sentences.push(`${grams(returned)} goes back on ${spool.label}.`);
  }

  for (const { spool, net_g: left } of removal?.unchanged ?? []) {
    // The amount may be "at most", which the API doesn't say here, so it isn't named.
    sentences.push(
      left === null ? `${spool.label} stays Unknown.` : `Nothing goes back on ${spool.label}.`,
    );
  }

  if (removal?.opens_plate) {
    sentences.push(`${removal.plate_name ?? 'Its plate'} is open in your plan again.`);
  }

  sentences.push('You can undo this right after.');

  return sentences.join(' ');
}

/** The main button of a confirmed print with open lines. */
export function openLinesButton(page: PrintPageData, rows: readonly FilamentRow[]): string {
  const open = rows.filter((row) => row.how === 'Needs you');

  return open.length === 1 ? `Enter grams for ${open[0].spool}` : 'Finish the grams';
}
