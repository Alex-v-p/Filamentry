/** The orders of the library in words (D1, "Sort", and board G40). */
import type { LibraryOrder } from '../data/library-query';
import type { SortOrder } from '../data/library-types';

export interface SortChoice {
  order: SortOrder;

  words: string;

  /** The words once a list heading turned the order round. */
  reversedWords?: string;

  hint?: string;
}

export const SORT_CHOICES: readonly SortChoice[] = [
  { order: 'relevance', words: 'Best match first' },
  { order: 'recent', words: 'Last opened first' },
  { order: 'last_printed', words: 'Last printed first', reversedWords: 'Last printed last' },
  {
    order: 'added',
    words: 'Newest first',
    reversedWords: 'Oldest first',
    hint: 'By the day you added it',
  },
  { order: 'name', words: 'Name, A to Z', reversedWords: 'Name, Z to A' },
  {
    order: 'least_filament',
    words: 'Least filament first',
    reversedWords: 'Most filament first',
    hint: 'Unknown amounts come last',
  },
];

export function orderWords({ order, reversed }: LibraryOrder): string {
  const choice = SORT_CHOICES.find((one) => one.order === order)!;

  return reversed ? (choice.reversedWords ?? choice.words) : choice.words;
}

/** "Best match first" only exists while there are search words. */
export function sortChoices(hasWords: boolean): readonly SortChoice[] {
  return hasWords ? SORT_CHOICES : SORT_CHOICES.filter((choice) => choice.order !== 'relevance');
}
