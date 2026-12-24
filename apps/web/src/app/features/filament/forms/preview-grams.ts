/**
 * The few figures that the boards show before a save, and that no endpoint answers yet: what a
 * weighing of a spool that doesn't exist yet gives, what throwing away or adding leaves, and how
 * short a plan would be. Exact decimal arithmetic, never floating point.
 *
 * ASSUMPTION(web-preview-grams): the server has no preview for these, so they are worked out here.
 * Replace them with server figures once there are endpoints. Nothing here is ever saved.
 */
import { fromThousandths, toThousandths } from '../../../core/format/decimal';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';

/** `first + second`; null when either is unknown. */
export function addGrams(first: string | null, second: string | null): string | null {
  return combine(first, second, (a, b) => a + b);
}

/** `first - second`; null when either is unknown. */
export function takeGrams(first: string | null, second: string | null): string | null {
  return combine(first, second, (a, b) => a - b);
}

/** True when both are known and the first is the smaller amount. */
export function isLess(first: string | null, second: string | null): boolean {
  const a = toThousandths(first);
  const b = toThousandths(second);

  return a !== null && b !== null && a < b;
}

export function isPositive(grams: string | null): boolean {
  return (toThousandths(grams) ?? 0n) > 0n;
}

/** As it was entered or stored, without trailing zeros: "12.7 g", "1,214 g". */
export function exactGrams(grams: string | null): string {
  if ((toThousandths(grams) ?? 0n) < 0n) {
    return 'Probably empty';
  }

  return formatGramsAmount(grams, 'used') ?? 'Unknown';
}

function combine(
  first: string | null,
  second: string | null,
  operation: (a: bigint, b: bigint) => bigint,
): string | null {
  const a = toThousandths(first);
  const b = toThousandths(second);

  return a === null || b === null ? null : fromThousandths(operation(a, b), 3);
}
