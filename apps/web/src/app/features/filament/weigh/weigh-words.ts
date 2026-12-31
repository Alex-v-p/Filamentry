/** The sentences of the questions and results of weighing, in the words of D4. */
import { toThousandths } from '../../../core/format/decimal';
import { formatGramsDifference } from '../../../shared/ui/numbers/amounts';
import type { AmountOut } from '../data/filament-types';
import { reservedText, reservedWasteNote, roundedGrams } from '../text/amount-text';
import type { HoldOut, PrintInQuestion, WeighPreview } from './weigh-types';

const NAMED_PRINTS = 3;

export function printName(print: PrintInQuestion): string {
  return print.name ?? 'A print';
}

export function grams(value: string | null): string {
  return value === null ? 'Unknown' : roundedGrams(value, 'onSpool');
}

/** "3 g less than before"; null when the amount before or after is unknown. */
export function differenceText(delta: string | null): string | null {
  const difference = formatGramsDifference(delta, '0');

  return difference === null ? null : `${difference} than before`;
}

/** The hold of one print on this spool, if it holds a known number of grams. */
export function holdOfPrint(holds: readonly HoldOut[], attemptId: string): HoldOut | null {
  return holds.find((hold) => hold.print_id === attemptId && hold.grams !== null) ?? null;
}

/** "150 g for plate 06, Front hood and grille", "174 g for 2 plates", or null for none. */
export function reservedRow(amount: AmountOut, holds: readonly HoldOut[]): string | null {
  if ((toThousandths(amount.reserved_g) ?? 0n) === 0n) {
    return null;
  }

  const counting = holds.filter((hold) => hold.counts);
  const [only] = counting;
  const waste = reservedWasteNote(amount);
  const oneNamed = counting.length === 1 && only.held_as === 'reservation' && only.label;
  const reserved = oneNamed
    ? `${roundedGrams(amount.reserved_g, 'reserved')} for ${only.label}`
    : reservedText(amount, counting.length);

  return waste ? `${reserved}, ${waste}` : reserved;
}

/** "Plate 06, Front hood and grille, needs 150 g on this spool." Only for one plate. */
export function neededByPlate(holds: readonly HoldOut[]): string | null {
  const counting = holds.filter((hold) => hold.counts);
  const [only] = counting;

  if (
    counting.length !== 1 ||
    only.held_as !== 'reservation' ||
    !only.label ||
    only.grams === null
  ) {
    return null;
  }

  const name = only.label.charAt(0).toUpperCase() + only.label.slice(1);

  return `${name}, needs ${roundedGrams(only.grams, 'reserved')} on this spool.`;
}

function namesOf(prints: readonly PrintInQuestion[]): string {
  const names = prints.map(printName);

  if (names.length > NAMED_PRINTS) {
    const more = names.length - NAMED_PRINTS;

    return `${names.slice(0, NAMED_PRINTS).join(', ')} and ${more} more`;
  }

  return names.length === 1 ? names[0] : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;
}

/** What one print of the question "not confirmed yet" means for this weighing (H5.4, H5.7, H5.8). */
export function unconfirmedText(preview: WeighPreview): string {
  const { prints, before, delta_g } = preview;

  if (prints.length > 1) {
    return (
      `${prints.length} prints used this spool since you last weighed it: ${namesOf(prints)}. ` +
      'Their filament is already in this weighing, so confirming them won’t take it off again.'
    );
  }

  const [only] = prints;
  const name = only ? printName(only) : 'A print';

  if (only && !only.result_known) {
    return (
      `${name} used this spool, but its result is unknown. It stays in “Prints to confirm”. ` +
      'Its filament is already in this weighing and won’t come off again.'
    );
  }

  const isReliable = before.certainty === 'measured' || before.certainty === 'old_reading';
  const isLighter = (toThousandths(delta_g) ?? 0n) < 0n;

  if (isLighter && !isReliable && before.certainty === 'rough' && before.net_g !== null) {
    const difference = grams(delta_g!.replace('-', ''));

    return (
      `≈${grams(before.net_g)} was a rough amount, so the ${difference} isn’t saved as filament ` +
      `of ${name}. It only corrects the spool. ${name} stays in “Prints to confirm”.`
    );
  }

  if (!isReliable) {
    return (
      `The amount before was ${unreliableKind(before)}, so the difference isn’t saved as ` +
      `filament of ${name}.`
    );
  }

  return (
    `1 print used this spool since you last weighed it: ${name}. Its filament is already in ` +
    'this weighing, so confirming it won’t take it off again.'
  );
}

function unreliableKind(before: AmountOut): string {
  if (before.certainty === 'at_most') {
    return `at most ${grams(before.net_g)}`;
  }

  return before.certainty === 'unknown' || before.net_g === null ? 'unknown' : before.certainty;
}

/** Why the weighing doesn't say what the print of the form used (H5.13). */
export function notMeasuredText(reason: string, before: AmountOut, print: string): string | null {
  const tells = `so this doesn’t tell what ${print} used.`;

  switch (reason) {
    case 'rough':
    case 'estimated':
    case 'unknown':
      return `The amount before was ${reason}, ${tells}`;
    case 'at_most':
      return `The amount before was at most ${grams(before.net_g)}, ${tells}`;
    case 'not_lighter':
      return `The spool didn’t get lighter, ${tells}`;
    case 'other_print':
      return `Another print used this spool too, ${tells}`;
    default:
      return null;
  }
}
