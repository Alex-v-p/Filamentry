/** The short words of a proposal, put together from the server's figures. Nothing is added up. */
import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';
import { formatGrams } from '../../../core/format/grams';
import { DISPLAY_TIME_ZONE, formatTime, parseInstant } from '../../../core/format/instant';

export type ProposalView = components['schemas']['ProposalView'];

export type PlateView = components['schemas']['PlateView'];

export type SpoolInPlan = components['schemas']['SpoolInPlan'];

export type SmallestChange = components['schemas']['SmallestChangeView'];

export type Shortage = components['schemas']['PlateShortageView'];

type CauseView = components['schemas']['CauseView'];

export type TotalsView = components['schemas']['TotalsView'];

const DAY = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  weekday: 'short',
  day: 'numeric',
  month: 'short',
});

const DAY_WITH_YEAR = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  weekday: 'short',
  day: 'numeric',
  month: 'short',
  year: 'numeric',
});

/** The plan it is compared with was made on another clock (D9, "Which clock"). */
export function comparesTwoClocks(causes: readonly CauseView[]): boolean {
  return causes.some((cause) => cause.facts['compares_two_clocks'] === true);
}

/** `"Mon 19 Jan, 09:49"`, or "Unknown". */
export function whenText(value: string | null | undefined, withYear = false): string {
  const instant = parseInstant(value);

  return instant === null
    ? 'Unknown'
    : `${(withYear ? DAY_WITH_YEAR : DAY).format(instant).replace(',', '')}, ${formatTime(value)}`;
}

export function gramsText(value: string | null | undefined): string {
  return formatGrams(value, 0) ?? 'Unknown';
}

export function countText(value: number | null): string {
  return value === null ? 'Unknown' : String(value);
}

export function plateName(plate: PlateView): string {
  const name = plate.name ?? 'Unknown plate';
  const copy = plate.has_copies ? `, copy ${plate.copy_number}` : '';
  const again = plate.try_number > 1 ? `, try ${plate.try_number}` : '';

  return `${name}${copy}${again}`;
}

export function plateNames(plates: readonly PlateView[]): string {
  return plates.map(plateName).join(', ') || 'the plate';
}

export function spoolName(spool: SpoolInPlan): string {
  return spool.code ? `${spool.label} ${spool.code}` : spool.label;
}

export function changeLabel(change: SmallestChange): string {
  const plates = plateNames(change.plates);
  const spool = change.spool ? spoolName(change.spool) : null;

  switch (change.kind) {
    case 'leave_out':
      return `Leave ${plates} out`;
    case 'weigh_again':
      return `Weigh ${spool ?? 'the spool'}`;
    case 'add_spool':
      return 'Add spool';
    case 'split_plate':
      return `Split ${plates} in OrcaSlicer`;
    case 'allow_once':
      return `Let ${plates} print overnight once`;
    case 'move_deadline':
      return change.deadline_at
        ? `Move deadline to ${whenText(change.deadline_at)}`
        : 'Move the deadline';
    case 'print_rest_first':
      return 'Print the rest first';
    case 'other_colour':
      return `Use ${change.colour_name?.toLowerCase() ?? 'another colour'} for ${plates}`;
  }
}

/** What the plan becomes with a change. It is never said to fit while it needs new figures. */
export function changeEffect(change: SmallestChange): string {
  if (change.kind === 'other_colour') {
    return 'Needs your OK and new grams and print time.';
  }

  const holds = change.minimum_g
    ? `The spool must hold at least ${gramsText(change.minimum_g)}. `
    : '';

  if (change.totals === null) {
    return `${holds}Unknown until you add the sliced files.`;
  }

  const { plates_planned, plates_total, off_bed_at } = change.totals;
  const later = change.ends_later_s ? `, ${laterText(change.ends_later_s)}` : '';

  return `${holds}${plates_planned} of ${plates_total} plates, off the bed ${whenText(off_bed_at)}${later}.`;
}

export function laterText(seconds: number): string {
  return `${formatDuration(Math.abs(seconds))} ${seconds < 0 ? 'earlier' : 'later'}`;
}

const CHANGED_WORDS: Record<components['schemas']['ChangedInput'], string> = {
  draft: 'what to print',
  weight: 'a weight',
  slot: 'a slot',
  estimate: 'an estimate',
  rules: 'your hours or rules',
  project: 'a project',
  print: 'a print',
  first_start_passed: 'the time of the first start has passed',
};

export function changedText(changed: ProposalView['changed']): string {
  const words = changed.map((one) => CHANGED_WORDS[one]);

  return words.length ? `Changed: ${words.join(', ')}.` : '';
}
