/**
 * Whole grams as D5 ("Rounding") says them: what is free is cut down, what is reserved, needed or
 * short is rounded up. Exact on the decimal string. Null: unknown.
 */
import { toThousandths } from '../../../core/format/decimal';

const GRAM = 1000n;

export function gramsDown(value: string | null | undefined): string | null {
  const thousandths = toThousandths(value);

  return thousandths === null ? null : `${thousandths / GRAM} g`;
}

export function gramsUp(value: string | null | undefined): string | null {
  const thousandths = toThousandths(value);

  return thousandths === null ? null : `${(thousandths + GRAM - 1n) / GRAM} g`;
}
