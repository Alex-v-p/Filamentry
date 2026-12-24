/** "Proven fit" is the choice "A revision fits" of Fit result, however it came to be on (D1). */
import type { LibraryFilters } from '../data/library-filters';

export function isProven({ proven, fit }: LibraryFilters): boolean {
  return proven || (fit.length === 1 && fit[0] === 'fits');
}
