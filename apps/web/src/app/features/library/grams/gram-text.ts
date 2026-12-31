/** The words of a row of "Filament needed" (boards G36 and G37). */
import type { components } from '../../../core/api/generated/api';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import { timeText } from '../../planner/text/tentative';
import { plannedMoment } from '../tiles/tile-dates';
import { filamentWords, isLittleLeft, reasonSentence } from '../fits/fit-words';

export type GramRow = components['schemas']['GramRow'];

const SOURCE_WORDS: Record<NonNullable<GramRow['source']>, string> = {
  slicer: 'Slicer estimate',
  entered: 'Entered by you',
  last_print: 'Last print',
};

export function rowName({ model, plate, plates_total }: GramRow): string {
  return plate && plates_total > 1 ? `${model.name}, plate ${plate.number}` : model.name;
}

/** Nothing when the plate is only called by its number, which the row's name already says. */
function ownPlateName({ plate }: GramRow): string {
  const name = plate?.name ?? '';
  const isNumberOnly = /^plate\s*0*(\d+)$/i.exec(name)?.[1] === String(Number(plate?.number));

  return isNumberOnly ? '' : name;
}

/** The second line: what the plate is, and how many more match. */
export function aboutPlate(row: GramRow): string | null {
  const start =
    row.source === 'last_print'
      ? 'No slicer estimate, so this is what the last print used.'
      : ownPlateName(row);
  const more = row.more_matching_plates;

  if (more === 0) {
    return start || null;
  }

  const others = `${more} more ${more === 1 ? 'plate' : 'plates'}`;

  return start ? `${start.replace(/\.$/, '')}, and ${others}.` : `And ${others}.`;
}

export function sourceWords(row: GramRow): string | null {
  return row.source ? SOURCE_WORDS[row.source] : null;
}

/** As the slicer or the owner gave it; "Unknown" is always the word. */
export function gramsWords(row: GramRow): string {
  const kind = row.source === 'last_print' ? 'used' : 'exact';
  const amount = formatGramsAmount(row.grams, kind);

  if (amount === null) {
    return 'Unknown';
  }

  return row.waste_missing ? `${amount} without colour-change waste` : amount;
}

export interface SpoolWords {
  text: string;

  /** When less than 5 g is left, the whole line is amber. */
  isAmber: boolean;

  /** A second line in amber: why nobody can say yet. */
  warning: string | null;
}

/** "Can't say yet" about a spool that a print outside the plan holds. */
function inUseWarning(verdict: NonNullable<GramRow['on_spools']>): string | null {
  const reason = verdict.reason;

  if (!reason) {
    return null;
  }

  if (reason.code !== 'spool_in_use') {
    return reasonSentence(reason);
  }

  const name = reason.print?.name ?? 'a print';
  const code = reason.spool?.code ? ` ${reason.spool.code}` : '';
  const spool = `${reason.spool?.label ?? 'a spool'}${code}`;

  switch (reason.print?.end) {
    case 'ended':
      return `Can’t say yet: confirm the print of ${name} first.`;
    case 'not_known':
      return `Can’t say yet: ${name} may still be using ${spool}.`;
    default:
      return `Can’t say yet: ${name} is still printing from ${spool}.`;
  }
}

/** "Planned tonight at 19:16, 27 g reserved". */
function plannedWords(planned: NonNullable<GramRow['planned']>, nowMs: number): string {
  const moment = planned.starts_at && plannedMoment(planned.starts_at, nowMs);
  const when = moment
    ? `Planned ${timeText(moment, planned.is_tentative, 'sentence')}`
    : 'Planned, time unknown';
  const reserved = formatGramsAmount(planned.reserved_g, 'reserved');

  return reserved ? `${when}, ${reserved} reserved` : `${when}, not all of it reserved yet`;
}

/** What the grams with spare mean for the spools, or what the plan holds for the plate. */
export function spoolWords(row: GramRow, nowMs: number): SpoolWords | null {
  if (row.planned) {
    return { text: plannedWords(row.planned, nowMs), isAmber: false, warning: null };
  }

  const amount = formatGramsAmount(row.reserve_g, 'reserved');

  if (amount === null) {
    return null;
  }

  const spare = `${amount} with spare.`;
  const verdict = row.on_spools;
  const plain = { text: spare, isAmber: false, warning: null };

  if (verdict?.state === 'fits' && verdict.least_left) {
    const free = formatGramsAmount(verdict.least_left.free_g, 'free');
    const text = `${spare} ${verdict.least_left.spool.label} has ${free} free.`;

    return { ...plain, text, isAmber: isLittleLeft(verdict) };
  }

  if (verdict?.state === 'does_not_fit') {
    const filament = filamentWords(
      row.material ?? verdict.shortfall?.material,
      row.colour_name ?? verdict.shortfall?.colour_name,
    );
    const spool = filament ? `${filament} spool` : 'spool';

    return { ...plain, text: `${spare} No ${spool} has enough.` };
  }

  return verdict ? { ...plain, warning: inUseWarning(verdict) } : plain;
}
