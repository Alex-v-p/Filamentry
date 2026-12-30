/**
 * Grams as the owner types them when weighing (D4, "Entering grams"). This goes before the rules of
 * D0 for grams: a dot or a comma is the decimal sign, except a comma followed by exactly three
 * digits, which is thousands, unless the number starts with 0. The text stays exact: nothing passes
 * through a float.
 */
import { toThousandths } from '../../../core/format/decimal';

export interface GramsRange {
  /** Whole grams; 0 is the smallest. */
  maximum: number;

  emptyMessage: string;

  tooMuchMessage: string;
}

export const SCALE_WEIGHT: GramsRange = {
  maximum: 9999,
  emptyMessage: 'Enter the weight on the scale.',
  tooMuchMessage: 'Enter at most 9,999 g.',
};

export const EMPTY_SPOOL_WEIGHT: GramsRange = {
  maximum: 2000,
  emptyMessage: '',
  tooMuchMessage: 'Enter 0 to 2,000 g.',
};

export interface GramsEntry {
  /** A decimal string such as "356" or "12.75"; null when there is no usable number. */
  value: string | null;

  problem: string | null;
}

const NOT_A_NUMBER = 'Use a number, like 356.';
const TOO_MANY_DECIMALS = 'Use at most two decimals.';

const UNIT = /\s*(?:g|grams?)\.?$/i;
const WITH_THOUSANDS = /^[1-9]\d{0,2}(,\d{3})+(\.\d*)?$/;
const PLAIN = /^(\d+([.,]\d*)?|[.,]\d+)$/;

export function readGrams(text: string, range: GramsRange): GramsEntry {
  const typed = text.trim().replace(UNIT, '').trim();

  if (typed === '') {
    return { value: null, problem: text.trim() ? NOT_A_NUMBER : range.emptyMessage || null };
  }

  const plain = WITH_THOUSANDS.test(typed) ? typed.replaceAll(',', '') : typed;

  if (!PLAIN.test(plain)) {
    return { value: null, problem: NOT_A_NUMBER };
  }

  const [whole, typedDecimals = ''] = plain.split(/[.,]/);
  if (typedDecimals.length > 2) {
    return { value: null, problem: TOO_MANY_DECIMALS };
  }

  const decimals = typedDecimals.replace(/0+$/, '');
  const value = `${whole.replace(/^0+(?=\d)/, '') || '0'}${decimals ? `.${decimals}` : ''}`;

  if (toThousandths(value)! > BigInt(range.maximum) * 1000n) {
    return { value: null, problem: range.tooMuchMessage };
  }

  return { value, problem: null };
}
