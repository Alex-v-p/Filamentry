import { toThousandths } from '../../../core/format/decimal';
import { gramsText, parseGrams } from '../../ui/forms';
import { parsedProblem, parsedValue } from '../../ui/forms/values/parsed';

/** A single separator in print usage is decimal. Never display a grouping comma here. */
export function printGramsText(value: string): string {
  return gramsText(value).replaceAll(',', '');
}

export function parsePrintGrams(text: string): ReturnType<typeof parseGrams> {
  const number = text
    .trim()
    .replace(/\s*(g|gram|grams)\.?$/i, '')
    .trim();
  const match = /^(\d+)[.,](\d+)$/.exec(number);
  if (!match) {
    return parseGrams(text);
  }

  const decimals = match[2].replace(/0+$/, '');
  if (decimals.length > 3) {
    return parsedProblem('Use at most three decimals, like 12.345.');
  }

  const value = match[1].replace(/^0+(?=\d)/, '') + '.' + decimals.padEnd(2, '0');
  return toThousandths(value)! > 99999000n
    ? parsedProblem('Use 0 to 99,999 g.')
    : parsedValue(value);
}
