/**
 * Writes amounts of filament as docs/design board P12. Every kind rounds in the direction that
 * can never promise more filament than there is. `null` always means "unknown".
 */
import { fromThousandths, toThousandths } from '../../../core/format/decimal';
import { sumGrams } from '../../../core/format/grams';

/**
 * - `onSpool`, `estimate`: whole grams, to the nearest.
 * - `used`: as entered, without zeros at the end.
 * - `reserved`: up. `free`: down, and below zero written as a shortage.
 * - `short`: a shortage, up.
 * - `exact`: two decimals, on the item itself.
 *
 * What is on a spool (`onSpool`, `exact`) is "Probably empty" when its sum ends below zero.
 */
export type GramsKind = 'onSpool' | 'estimate' | 'used' | 'reserved' | 'free' | 'short' | 'exact';

type Rounding = 'nearest' | 'up' | 'down';

const ONE_GRAM = 1000n;

export interface CountWords {
  one: string;
  many: string;
}

export interface GramsTotalText {
  /** `"At least 12.50 g"` when a part is missing. */
  value: string;
  /** `"1 of 2 plates unknown"`, or `null` when every part is known. */
  note: string | null;
}

/** `"1,214"`: thousands are separated in the whole part only. */
export function groupThousands(plainNumber: string): string {
  const [whole, fraction] = plainNumber.split('.');
  const grouped = whole.replace(/\B(?=(\d{3})+$)/g, ',');

  return fraction === undefined ? grouped : `${grouped}.${fraction}`;
}

function wholeGrams(thousandths: bigint, rounding: Rounding): string {
  if (rounding === 'nearest') {
    return groupThousands(fromThousandths(thousandths, 0));
  }

  // `bigint` division drops the remainder, which is downwards only for positive numbers.
  let grams = thousandths / ONE_GRAM;
  const remainder = thousandths % ONE_GRAM;

  if (rounding === 'up' && remainder > 0n) {
    grams += 1n;
  } else if (rounding === 'down' && remainder < 0n) {
    grams -= 1n;
  }

  return groupThousands(grams.toString());
}

export function formatGramsAmount(
  value: string | null | undefined,
  kind: GramsKind = 'onSpool',
): string | null {
  const thousandths = toThousandths(value);

  if (thousandths === null) {
    return null;
  }

  if (thousandths < 0n && (kind === 'onSpool' || kind === 'exact')) {
    return 'Probably empty';
  }

  switch (kind) {
    case 'used':
      return `${groupThousands(fromThousandths(thousandths, 3).replace(/\.?0+$/, ''))} g`;
    case 'exact':
      return `${groupThousands(fromThousandths(thousandths, 2))} g`;
    case 'reserved':
      return `${wholeGrams(thousandths, 'up')} g`;
    case 'short':
      return `${wholeGrams(thousandths < 0n ? -thousandths : thousandths, 'up')} g short`;
    case 'free':
      return thousandths < 0n
        ? `${wholeGrams(-thousandths, 'up')} g short`
        : `${wholeGrams(thousandths, 'down')} g`;
    default:
      return `${wholeGrams(thousandths, 'nearest')} g`;
  }
}

/** `first - second` as an exact decimal; `null` when either is unknown. */
export function subtractGrams(
  first: string | null | undefined,
  second: string | null | undefined,
): string | null {
  const minuend = toThousandths(first);
  const subtrahend = toThousandths(second);

  if (minuend === null || subtrahend === null) {
    return null;
  }

  return fromThousandths(minuend - subtrahend, 3);
}

/** `"At least 12.50 g"` with `"1 of 2 plates unknown"`; `"Unknown"` when nothing is known. */
export function formatGramsTotal(
  parts: readonly (string | null | undefined)[],
  words: CountWords,
  kind: 'estimate' | 'exact' = 'exact',
): GramsTotalText {
  const total = sumGrams(parts);
  const known = formatGramsAmount(total.known, kind);

  if (known === null) {
    return { value: 'Unknown', note: null };
  }

  if (total.unknownCount === 0) {
    return { value: known, note: null };
  }

  const count = total.knownCount + total.unknownCount;
  const noun = count === 1 ? words.one : words.many;

  return { value: `At least ${known}`, note: `${total.unknownCount} of ${count} ${noun} unknown` };
}

/** `"3 g less"` or `"3 g more"`, in words so that plus and minus can't be misread. */
export function formatGramsDifference(
  value: string | null | undefined,
  onRecord: string | null | undefined,
): string | null {
  const difference = toThousandths(subtractGrams(value, onRecord));

  if (difference === null) {
    return null;
  }

  const magnitude = difference < 0n ? -difference : difference;
  const grams = wholeGrams(magnitude, 'nearest');

  if (grams === '0') {
    return 'No difference';
  }

  return `${grams} g ${difference < 0n ? 'less' : 'more'}`;
}
