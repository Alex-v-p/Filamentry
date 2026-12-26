/**
 * Comparing two amounts of the server, or a typed one with a limit. The page never adds or takes
 * off grams: every amount comes from the server.
 */
import { toThousandths } from '../../../core/format/decimal';

/** True when both are known and the first is the smaller amount. */
export function isLess(first: string | null, second: string | null): boolean {
  const a = toThousandths(first);
  const b = toThousandths(second);

  return a !== null && b !== null && a < b;
}

export function isPositive(grams: string | null): boolean {
  return (toThousandths(grams) ?? 0n) > 0n;
}
