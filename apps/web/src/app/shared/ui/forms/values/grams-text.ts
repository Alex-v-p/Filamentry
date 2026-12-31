import { fromThousandths, toThousandths } from '../../../../core/format/decimal';
import { Parsed, parsedProblem, parsedValue } from './parsed';

/**
 * Typed grams as exact decimal strings with two places ("1.50"). The text is only cut up and put
 * together again, so nothing passes through a float.
 */

export const MAX_GRAMS = '99999.00';

const RANGE_PROBLEM = 'Use 0 to 99,999 g.';
const NUMBER_PROBLEM = 'Enter a number, like 359 or 12.5.';
const DECIMALS_PROBLEM = 'Use at most two decimals, like 12.75.';

const UNIT = /\s*(g|gram|grams)\.?$/i;
const GROUPED = /^[1-9]\d{0,2}(?:([,.\s])\d{3})(?:\1\d{3})*$/;

interface SplitNumber {
  whole: string;
  decimals: string;
}

export function parseGrams(text: string): Parsed<string> {
  const number = text.trim().replace(UNIT, '').trim();

  if (number === '') {
    // A unit alone was a number that got lost.
    return text.trim() === '' ? parsedValue<string>(null) : parsedProblem(NUMBER_PROBLEM);
  }

  if (/^-\s*\d/.test(number)) {
    return parsedProblem(RANGE_PROBLEM);
  }

  const split = splitNumber(number);

  if (!split) {
    return parsedProblem(NUMBER_PROBLEM);
  }

  const decimals = split.decimals.replace(/0+$/, '');

  if (decimals.length > 2) {
    return parsedProblem(DECIMALS_PROBLEM);
  }

  const whole = split.whole.replace(/^0+(?=\d)/, '');
  const value = `${whole}.${decimals.padEnd(2, '0')}`;

  if (toThousandths(value)! > toThousandths(MAX_GRAMS)!) {
    return parsedProblem(RANGE_PROBLEM);
  }

  return parsedValue(value);
}

/** The normal form in a field: "1,214" for whole grams, else "1,081.47". */
export function gramsText(value: string | null): string {
  const thousandths = toThousandths(value);

  if (thousandths === null) {
    return '';
  }

  const [whole, decimals] = fromThousandths(thousandths, 3).split('.');
  // A third decimal from the server stays visible: hiding it would change the amount on saving.
  const shown = decimals.endsWith('0') ? decimals.slice(0, 2) : decimals;

  return groupThousands(whole) + (/^0+$/.test(shown) ? '' : `.${shown}`);
}

/** Equal amounts, however many zeros the server or the field writes. */
export function sameGrams(first: string | null, second: string | null): boolean {
  return toThousandths(first) === toThousandths(second);
}

export function groupThousands(digits: string): string {
  return digits.replace(/\B(?=(\d{3})+$)/g, ',');
}

function splitNumber(text: string): SplitNumber | null {
  const separators = text.replace(/\d/g, '');

  if (!/^\d/.test(text) || !/\d$/.test(text) || !/^[\s,.]*$/.test(separators)) {
    return null;
  }

  if (separators === '') {
    return { whole: text, decimals: '' };
  }

  // "1,214" and "1.214" are thousands. After a leading 0, as in "0.125", they can't be.
  if (GROUPED.test(text)) {
    return { whole: text.replace(/\D/g, ''), decimals: '' };
  }

  const decimalAt = Math.max(text.lastIndexOf(','), text.lastIndexOf('.'));

  if (decimalAt < 0) {
    return null;
  }

  const whole = text.slice(0, decimalAt);
  const decimalSign = text[decimalAt];
  const isPlain = /^\d+$/.test(whole);
  const isGrouped = GROUPED.test(whole) && !whole.includes(decimalSign);

  return isPlain || isGrouped
    ? { whole: whole.replace(/\D/g, ''), decimals: text.slice(decimalAt + 1) }
    : null;
}
