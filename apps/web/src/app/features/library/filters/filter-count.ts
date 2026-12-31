/** The number of models on the line of the filters. */
import type { LibraryFilters } from '../data/library-filters';
import { modelCount } from './filter-words';

export function countWords(total: number, { fits, maxg }: LibraryFilters): string {
  if (fits) {
    return total === 1 ? '1 model fits' : `${total} models fit`;
  }

  if (maxg) {
    return total === 1 ? '1 match' : `${total} matches`;
  }

  return total === 0 ? 'No models' : modelCount(total);
}

/** Under the title with "Filament needed": "4 matches. For 1 more it’s unknown." */
export function matchSentence(matches: number, unknown: number): string {
  const found = matches === 1 ? '1 match.' : `${matches} matches.`;

  return unknown > 0 ? `${found} For ${unknown} more it’s unknown.` : found;
}
