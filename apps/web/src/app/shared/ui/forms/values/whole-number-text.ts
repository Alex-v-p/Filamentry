import { groupThousands } from './grams-text';
import { Parsed, parsedProblem, parsedValue } from './parsed';

/** A small whole number, with or without its unit: "15", "15 min". */
export function parseWholeNumber(text: string, unit = ''): Parsed<number> {
  const trimmed = text.trim().toLowerCase();

  if (trimmed === '') {
    return parsedValue<number>(null);
  }

  const unitText = unit.toLowerCase();
  const digits =
    unitText && trimmed.endsWith(unitText) ? trimmed.slice(0, -unitText.length).trim() : trimmed;

  // More digits than this could not be counted exactly.
  if (!/^-?\d{1,9}$/.test(digits)) {
    return parsedProblem('Use a whole number, like 12.');
  }

  return parsedValue(Number(digits));
}

/** "5,012" */
export function countText(count: number): string {
  return groupThousands(String(count));
}
