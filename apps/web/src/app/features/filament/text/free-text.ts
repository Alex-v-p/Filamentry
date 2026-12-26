/** "Free to use" and "Expected left", in words (D4, "Numbers" and "Where a state shows"). */
import { toThousandths } from '../../../core/format/decimal';
import type { AmountOut } from '../data/filament-types';
import { UNKNOWN_TEXT, qualified, roundedGrams } from './amount-text';

export interface LeftText {
  text: string;

  /** Too little for what is reserved: it shows with the warning icon. */
  isShort: boolean;
}

const UNKNOWN_UNTIL_TEXT = {
  print_ends: 'Unknown until the print ends',
  print_confirmed: 'Unknown until you confirm the print',
  weighed: 'Unknown until you weigh it',
} as const;

/** Why there is no number. */
function withoutNumber(amount: AmountOut): LeftText {
  const until = amount.free_unknown_until;

  return { text: until ? UNKNOWN_UNTIL_TEXT[until] : UNKNOWN_TEXT, isShort: false };
}

export function freeText(amount: AmountOut): LeftText {
  // A shortage counts even when the free grams can't be told.
  if (amount.short_g !== null && (toThousandths(amount.short_g) ?? 0n) > 0n) {
    const short = roundedGrams(amount.short_g, 'short');

    return { text: amount.short_is_at_least ? `At least ${short}` : short, isShort: true };
  }

  if (amount.certainty === 'unknown' || amount.free_g === null) {
    return withoutNumber(amount);
  }

  return { text: qualified(amount, roundedGrams(amount.free_g, 'free')), isShort: false };
}

/** `inRunningText` puts "About" in front, as a sentence does. */
export function expectedLeftText(
  amount: AmountOut,
  { inRunningText = false }: { inRunningText?: boolean } = {},
): LeftText {
  if (amount.certainty === 'probably_empty') {
    return { text: UNKNOWN_TEXT, isShort: false };
  }

  if (amount.expected_left_g === null) {
    return withoutNumber(amount);
  }

  if ((toThousandths(amount.expected_left_g) ?? 0n) < 0n) {
    return { text: roundedGrams(amount.expected_left_g, 'short'), isShort: true };
  }

  const grams = roundedGrams(amount.expected_left_g, 'estimate');
  const isAbout = inRunningText && !grams.startsWith('Less than');

  return { text: isAbout ? `About ${grams}` : grams, isShort: false };
}
