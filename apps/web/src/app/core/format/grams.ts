import { DECIMAL_PLACES, fromThousandths, toThousandths } from './decimal';

export interface GramsTotal {
  /** Sum of the known parts as a decimal string; `null` when no part is known. */
  known: string | null;
  knownCount: number;
  /** Parts without an amount. Anything above 0 means `known` is not the total. */
  unknownCount: number;
}

export function sumGrams(parts: readonly (string | null | undefined)[]): GramsTotal {
  let sum = 0n;
  let knownCount = 0;
  let unknownCount = 0;

  for (const part of parts) {
    const thousandths = toThousandths(part);

    if (thousandths === null) {
      unknownCount++;
    } else {
      sum += thousandths;
      knownCount++;
    }
  }

  // Only an empty list is truly zero; a list of unknowns is unknown.
  const isUnknown = knownCount === 0 && unknownCount > 0;
  const known = isUnknown ? null : fromThousandths(sum, DECIMAL_PLACES);

  return { known, knownCount, unknownCount };
}

/** `"12.50 g"`, or `null` when the amount is unknown. */
export function formatGrams(value: string | null | undefined, places = 2): string | null {
  const thousandths = toThousandths(value);

  return thousandths === null ? null : `${fromThousandths(thousandths, places)} g`;
}
