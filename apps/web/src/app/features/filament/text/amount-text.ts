/**
 * What is on a spool and what is reserved, in words (D4, "Numbers" and "Where a state shows").
 * The server works out every amount; here it is only rounded and written. Unknown is never 0.
 */
import { toThousandths } from '../../../core/format/decimal';
import { GramsKind, formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import type { AmountOut, LastWeighing } from '../data/filament-types';

export const UNKNOWN_TEXT = 'Unknown';

export const PROBABLY_EMPTY_TEXT = 'Probably empty';

/** Stands with an amount or an estimate that `amount_misses_waste` marks. */
export const WASTE_MISSING_TEXT = 'Colour-change waste probably not included.';

const HALF_GRAM = 500n;

/** More than nothing never reads as "0 g". */
export function roundedGrams(grams: string, kind: GramsKind): string {
  const thousandths = toThousandths(grams);
  const isRoundedUp = kind === 'reserved' || kind === 'short';

  if (thousandths !== null && thousandths > 0n && thousandths < HALF_GRAM && !isRoundedUp) {
    return 'Less than 1 g';
  }

  return formatGramsAmount(grams, kind) ?? UNKNOWN_TEXT;
}

/** As it was entered or stored, without trailing zeros: "12.7 g", "1,214 g". */
export function exactGrams(grams: string | null): string {
  if ((toThousandths(grams) ?? 0n) < 0n) {
    return PROBABLY_EMPTY_TEXT;
  }

  return formatGramsAmount(grams, 'used') ?? UNKNOWN_TEXT;
}

/** "At most" or "About" in front of the grams, when the amount isn't sure enough to stand alone. */
export function qualified(amount: AmountOut, grams: string): string {
  if (grams.startsWith('Less than')) {
    return grams;
  }

  if (amount.certainty === 'at_most') {
    return `At most ${grams}`;
  }

  const isOldWithEstimates =
    amount.certainty === 'old_reading' && (toThousandths(amount.estimated_since_g) ?? 0n) !== 0n;

  if (amount.certainty === 'rough' || amount.certainty === 'estimated' || isOldWithEstimates) {
    return `About ${grams}`;
  }

  return grams;
}

/** "On the spool", also on a slot card. */
export function onSpoolText(amount: AmountOut): string {
  if (amount.certainty === 'probably_empty') {
    return PROBABLY_EMPTY_TEXT;
  }

  if (amount.certainty === 'unknown' || amount.net_g === null) {
    return UNKNOWN_TEXT;
  }

  return qualified(amount, roundedGrams(amount.net_g, 'onSpool'));
}

/** "392 less 200 empty", only while that is the number that shows. */
export function scaleText(amount: AmountOut, weighing: LastWeighing | null): string | null {
  const isShown = amount.certainty !== 'unknown' && amount.certainty !== 'probably_empty';

  if (!isShown || !weighing?.is_whole_story) {
    return null;
  }

  if (weighing.gross_g === null || weighing.tare_g === null) {
    return null;
  }

  const gross = formatGramsAmount(weighing.gross_g)!.replace(' g', '');
  const tare = formatGramsAmount(weighing.tare_g)!.replace(' g', '');

  return `${gross} less ${tare} empty`;
}

/** "None", "27 g", or "174 g for 2 plates". */
export function reservedText(amount: AmountOut, plates: number): string {
  if ((toThousandths(amount.reserved_g) ?? 0n) === 0n) {
    return 'None';
  }

  const grams = roundedGrams(amount.reserved_g, 'reserved');

  return plates > 1 ? `${grams} for ${plates} plates` : grams;
}

/** Goes with the reserved grams: small under them in the list, behind them in the weigh panel. */
export function reservedWasteNote(amount: AmountOut): string | null {
  return amount.reserved_misses_waste ? 'without colour-change waste' : null;
}
