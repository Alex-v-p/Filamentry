/**
 * From the server's verdicts and codes to sentences (D1, "Fits filament on hand"). The page never
 * works out grams or a fit itself.
 */
import type { components } from '../../../core/api/generated/api';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import { toThousandths } from '../../../core/format/decimal';
import type { StatusLine } from '../tiles/status-line';
import { andList } from '../filters/filter-words';

type Schemas = components['schemas'];

export type MaterialVerdict = Schemas['MaterialVerdict'];

export type CannotJudge = Schemas['CannotJudge'];

/** With less than this left on a spool the fit is amber. */
const LITTLE_LEFT_THOUSANDTHS = 5000n;

/** `"sage PLA"`, `"black"`, `"PLA"`; empty when neither is known. */
export function filamentWords(material?: string | null, colour?: string | null): string {
  return [colour?.toLowerCase(), material].filter(Boolean).join(' ');
}

/** `"sage PLA spool"`, and `"spool"` when nothing is known about it. */
function spoolOf(material?: string | null, colour?: string | null): string {
  return [filamentWords(material, colour), 'spool'].filter(Boolean).join(' ');
}

export function isLittleLeft(verdict: MaterialVerdict): boolean {
  const left = toThousandths(verdict.least_left?.left_g);

  return left !== null && left < LITTLE_LEFT_THOUSANDTHS;
}

function plates(count: number): string {
  return count === 1 ? '1 plate' : `${count} plates`;
}

/** The print in the way, by its name; the boards write "The label". */
function printName(reason: CannotJudge): string {
  return reason.print?.name ?? 'A print';
}

function spoolInUse(reason: CannotJudge): string {
  const spool = reason.spool?.label ?? 'a spool';

  if (reason.print?.end === 'not_known') {
    const code = reason.spool?.code ? ` ${reason.spool.code}` : '';
    const name = reason.print.name ?? 'a print';

    return `Can’t say yet: ${name} may still be using ${spool}${code}.`;
  }

  const needed = formatGramsAmount(reason.needed_g, 'reserved');
  const start = needed ? `${needed} needed. ` : '';
  const colour = reason.colour_name ? `${reason.colour_name.toLowerCase()} ` : '';
  const noOther = `and no other ${colour}spool has enough`;

  if (reason.print?.end === 'ended') {
    return `${start}${printName(reason)} used ${spool} and isn’t confirmed yet, ${noOther}`;
  }

  return (
    `${start}${printName(reason)} is still printing from ${spool}, ${noOther}. ` +
    'Weigh it after the print, or confirm the print with its grams'
  );
}

function slotUnknown(reason: CannotJudge): string {
  const needed = formatGramsAmount(reason.needed_g, 'reserved');
  const amount = needed ? ` with ${needed}` : '';
  const slot = reason.slot;
  // The printer never reported its slots, so no slot can be named.
  let unknown = 'its other slots are unknown';

  if (slot?.slot_kind === 'external') {
    unknown = 'the spool holder is unknown';
  } else if (slot?.slot_kind === 'feeder' && slot.channel !== null) {
    unknown = `slot ${slot.channel} is unknown`;
  }

  return `No ${spoolOf(reason.material, reason.colour_name)}${amount} in the printer, but ${unknown}`;
}

/** Several plates hold too few pieces of a part, and nobody knows which one to print again. */
function tooFewPieces(reason: CannotJudge): string {
  const held = `The plates hold ${reason.pieces_held} of the ${reason.pieces_needed} pieces`;

  // The name is left out for a model with only one part.
  return reason.part_name ? `${held} of ${reason.part_name}` : held;
}

/** One sentence per code of "Can't tell". */
export const REASON_SENTENCES: Record<CannotJudge['code'], (reason: CannotJudge) => string> = {
  no_file: () => 'No file saved yet',
  no_material: () => 'The file doesn’t name a material',
  no_colour: () => 'The file doesn’t name a colour',
  old_estimate: () => 'Old estimate, slice it again',
  not_confirmed: () => 'Shape not checked',
  no_estimate: (reason) => `No estimate for ${plates(reason.plates ?? 1)}`,
  incomplete_estimate: (reason) =>
    (reason.plates ?? 1) === 1
      ? 'The estimate for 1 plate isn’t complete'
      : `The estimates for ${reason.plates} plates aren’t complete`,
  too_few_pieces: tooFewPieces,
  never_weighed: (reason) =>
    reason.is_only_spool || !reason.spool
      ? `The only ${spoolOf(reason.material, reason.colour_name)} was never weighed`
      : `${reason.spool.label} was never weighed`,
  slot_unknown: slotUnknown,
  spool_in_use: spoolInUse,
  check_ran_out: () => 'The check took too long',
};

export function reasonSentence(reason: CannotJudge): string {
  return REASON_SENTENCES[reason.code](reason);
}

/** The first plate that fails, on the spool that comes closest. */
export function shortfallSentence(verdict: MaterialVerdict, loadedOnly: boolean): string {
  const shortfall = verdict.shortfall;

  if (!shortfall) {
    return '';
  }

  const needed = formatGramsAmount(shortfall.needed_g, 'reserved');
  const where = loadedOnly ? ' in the printer' : '';

  if (!shortfall.spool) {
    return `No ${spoolOf(shortfall.material, shortfall.colour_name)}${where}, ${needed} needed`;
  }

  const short = formatGramsAmount(shortfall.short_g, 'short');

  if (!short) {
    return `No ${spoolOf(shortfall.material, shortfall.colour_name)}${where} has enough`;
  }

  const amount = shortfall.at_least ? `at least ${short}` : short;
  const on = `on ${shortfall.spool.label}`;

  // A model with one plate leaves "Plate 01" out; a plate printed more than once names its copy.
  const plate =
    shortfall.plate && verdict.distinct_plates > 1 ? `Plate ${shortfall.plate.number}` : null;
  const copy = shortfall.copy ? `copy ${shortfall.copy}` : null;
  const which = [plate, copy].filter(Boolean).join(', ');

  if (!which) {
    return `${capitalised(amount)} ${on}`;
  }

  return `${capitalised(which)} is ${amount} ${on}`;
}

function capitalised(text: string): string {
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}`;
}

/** "Fits without the nut holder", "Fits without 3 optional parts". */
function leftOutWords(parts: MaterialVerdict['left_out_optional']): string | null {
  if (parts.length === 0) {
    return null;
  }

  const [only] = parts;

  if (parts.length === 1 && only.name) {
    return `Fits without the ${andList([only.name.toLowerCase()])}`;
  }

  return `Fits without ${parts.length} optional ${parts.length === 1 ? 'part' : 'parts'}`;
}

/** The status of a model that fits; it takes the place of the tile's status line. */
export function fitStatus(verdict: MaterialVerdict, loadedOnly = false): StatusLine {
  const leftOut = leftOutWords(verdict.left_out_optional);
  const isTight = isLittleLeft(verdict);
  let words = leftOut ?? 'Fits';

  if (!leftOut && isTight) {
    const left = formatGramsAmount(verdict.least_left!.left_g, 'free');

    words = `Fits, ${left} to spare`;
  }

  if (verdict.colour_change_waste_missing) {
    words = `${words}, without colour-change waste`;
  }

  if (leftOut) {
    const reason = verdict.left_out_shortfall
      ? shortfallSentence({ ...verdict, shortfall: verdict.left_out_shortfall }, loadedOnly)
      : verdict.left_out_reason && reasonSentence(verdict.left_out_reason);

    if (reason) {
      words = `${words}. ${reason}`;
    }
  }

  const isAmber = isTight || verdict.colour_change_waste_missing;

  return { kind: isAmber ? 'warn' : 'none', icon: isAmber ? 'warn' : 'check', words };
}

/** `"23 g with spare, Orange 1 has 612 g free"`: with several colours, the tightest spool. */
export function fitLine(verdict: MaterialVerdict): string | null {
  const least = verdict.least_left;

  if (!least) {
    return null;
  }

  const needed = formatGramsAmount(least.needed_g, 'reserved');
  const free = formatGramsAmount(least.free_g, 'free');

  return `${needed} with spare, ${least.spool.label} has ${free} free`;
}
