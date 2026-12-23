/**
 * Exact arithmetic for gram strings. Values are whole thousandths in a `bigint`, which matches
 * the API's `NUMERIC(12,3)` and never rounds the way floating point does.
 */

export const DECIMAL_PLACES = 3;

const DECIMAL_PATTERN = /^(-)?(\d+)(?:\.(\d*))?$/;

/** `null` when the text is absent or not a plain decimal with at most three places. */
export function toThousandths(value: string | null | undefined): bigint | null {
  const match = value === null || value === undefined ? null : DECIMAL_PATTERN.exec(value.trim());

  if (!match) {
    return null;
  }

  const [, minus, whole, fraction = ''] = match;

  // Extra zeros are harmless; extra digits would have to be rounded away.
  if (/[1-9]/.test(fraction.slice(DECIMAL_PLACES))) {
    return null;
  }

  const thousandths = BigInt(whole + fraction.padEnd(DECIMAL_PLACES, '0').slice(0, DECIMAL_PLACES));

  return minus ? -thousandths : thousandths;
}

/** Writes thousandths with `places` decimals, rounding halves away from zero. */
export function fromThousandths(thousandths: bigint, places: number): string {
  const divisor = 10n ** BigInt(DECIMAL_PLACES - places);
  const magnitude = thousandths < 0n ? -thousandths : thousandths;
  const rounded = (magnitude + divisor / 2n) / divisor;

  const digits = rounded.toString().padStart(places + 1, '0');
  const whole = digits.slice(0, digits.length - places);
  const fraction = digits.slice(digits.length - places);
  const sign = thousandths < 0n && rounded !== 0n ? '-' : '';

  return sign + (places ? `${whole}.${fraction}` : whole);
}
