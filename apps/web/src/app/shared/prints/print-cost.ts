/**
 * What a print's filament cost, in words (D2, "Print history and cost").
 *
 * The API gives exact decimal strings with up to eight places; they are rounded here, once.
 */
import { groupThousands } from '../ui/numbers/amounts';

const DECIMAL_PATTERN = /^(\d+)(?:\.(\d*))?$/;

/**
 * `"about € 0.28"`, `"less than € 0.01"`, `"at least € 0.20"` or `"Unknown"`.
 *
 * `isMinimum`: a part of the print has no price or no grams.
 */
export function printCostText(cost: string | null | undefined, isMinimum = false): string {
  const match = DECIMAL_PATTERN.exec(cost ?? '');

  if (!match) {
    return 'Unknown';
  }

  const [, whole, fraction = ''] = match;

  // Half a cent goes up.
  const roundsUp = (fraction[2] ?? '0') >= '5' ? 1n : 0n;
  const cents = BigInt(whole + fraction.padEnd(2, '0').slice(0, 2)) + roundsUp;

  // A spool that was free, or a spool that the print took nothing from.
  if (!/[1-9]/.test(whole + fraction)) {
    return isMinimum ? 'Unknown' : '€ 0.00';
  }

  if (cents === 0n) {
    // With a part unknown, "less than" would say too much about the whole print.
    return isMinimum ? 'Unknown' : 'less than € 0.01';
  }

  const digits = cents.toString().padStart(3, '0');
  const amount = `€ ${groupThousands(digits.slice(0, -2))}.${digits.slice(-2)}`;

  return `${isMinimum ? 'at least' : 'about'} ${amount}`;
}
