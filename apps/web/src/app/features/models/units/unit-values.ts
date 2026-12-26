/** What each answer to "Which unit is this file in?" gives (M30). */
import { sizeText } from '../../../shared/viewer/size-text';

export type UnitChoice = 'mm' | 'cm' | 'inch' | 'measured' | 'unknown';

export const MM_PER_UNIT = { mm: 1, cm: 10, inch: 25.4 } as const;

const COMPARED_TO: readonly (readonly [number, string])[] = [
  [8, 'a pea'],
  [25, 'a wine cork'],
  [65, 'a tennis ball'],
  [120, 'a CD'],
  [300, 'a sheet of paper'],
  [600, 'a chair seat'],
];

const LARGEST_COMPARED_MM = 1000;

/** "About as wide as a wine cork", by the largest side; nothing above a metre (D2). */
export function comparedWith(largestMm: number): string | null {
  if (largestMm > LARGEST_COMPARED_MM) {
    return null;
  }

  const nearest = COMPARED_TO.reduce((best, one) =>
    Math.abs(one[0] - largestMm) < Math.abs(best[0] - largestMm) ? one : best,
  );

  return `About as wide as ${nearest[1]}`;
}

/** `null` when the numbers of the file aren't known. */
export function sizeInUnit(
  fileNumbers: readonly number[] | null,
  unit: keyof typeof MM_PER_UNIT,
): { size: string; comparison: string | null } | null {
  if (!fileNumbers) {
    return null;
  }

  const millimetres = fileNumbers.map((number) => number * MM_PER_UNIT[unit]);

  return {
    size: sizeText(millimetres),
    comparison: comparedWith(Math.max(...millimetres)),
  };
}
