/** What a saved search keeps: the words, the filters and the sort of the page. */
import type { components } from '../../../core/api/generated/api';
import { LibraryQuestion, catalogueQuery } from '../data/library-query';

export type SavedFiltersInput = components['schemas']['SavedFilters-Input'];

export function savedFiltersOf(question: LibraryQuestion): SavedFiltersInput {
  // "Recently opened" is a list, not a filter, so it isn't kept.
  const { recent_only, ...query } = catalogueQuery(question);

  return { ...query, exact: false } as SavedFiltersInput;
}
