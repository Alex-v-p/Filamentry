/**
 * The filters in force, as the row of filters in use and "No model has all of these" show them:
 * in the order they were added.
 */
import type { LibraryFilters } from '../data/library-filters';
import type { LibraryPlace } from '../data/library-types';
import { FILTERS, FilterId, FilterNames, clearedFilter, summaryOf } from './filter-catalogue';
import { isProven } from './proven';

export type AppliedId = FilterId | 'fits' | 'proven' | 'fav';

export interface AppliedFilter {
  id: AppliedId;

  name: string;

  values: string[];

  /** Yes/no filters have only a cross; all others can be opened too. */
  isYesNo: boolean;

  /** The changes that take it off. */
  cleared: Partial<LibraryFilters>;
}

/** The filters that have a chip of their own, so "More filters" doesn't count them. */
export const CHIP_FILTERS: readonly AppliedId[] = ['fits', 'proven', 'material', 'size'];

function fitsWords({ fits, loaded }: LibraryFilters): string {
  const words = fits === 'all' ? 'Fits everything on the spools' : 'Fits filament on hand';

  return loaded ? `${words}, in the printer` : words;
}

export function appliedFilters(
  filters: LibraryFilters,
  names: FilterNames,
  addressNames: readonly string[],
  place: LibraryPlace['kind'],
): AppliedFilter[] {
  const found: (AppliedFilter & { addedAs: readonly string[] })[] = [];

  if (filters.fits) {
    found.push({
      id: 'fits',
      name: 'Fits filament on hand',
      values: [fitsWords(filters)],
      isYesNo: false,
      cleared: { fits: '', loaded: false },
      addedAs: ['fits'],
    });
  }

  if (isProven(filters)) {
    found.push({
      ...yesNo('proven', 'Proven fit', { proven: false, fit: [] }),
      addedAs: ['proven', 'fit'],
    });
  }

  // On the Favourites page that is the list itself, not a filter.
  if (filters.fav && place !== 'favourites') {
    found.push(yesNo('fav', 'Favourites', { fav: false }));
  }

  for (const definition of FILTERS) {
    // "Proven fit" stands by itself, and while it is on no other fit result counts.
    if (definition.id === 'fit' && isProven(filters)) {
      continue;
    }

    const values = summaryOf(definition, filters, names);

    if (values.length > 0) {
      found.push({
        id: definition.id,
        name: definition.name,
        values,
        isYesNo: false,
        cleared: clearedFilter(definition),
        addedAs: definition.addressNames,
      });
    }
  }

  // What the address doesn't hold, such as an unchanged saved search, keeps its order.
  const rank = (addedAs: readonly string[]) => {
    const places = addedAs.map((name) => addressNames.indexOf(name)).filter((at) => at >= 0);

    return places.length ? Math.min(...places) : addressNames.length;
  };

  return found
    .sort((first, second) => rank(first.addedAs) - rank(second.addedAs))
    .map(({ addedAs: _, ...filter }) => filter);
}

function yesNo(id: 'proven' | 'fav', name: string, cleared: Partial<LibraryFilters>) {
  return { id, name, values: [name], isYesNo: true, cleared, addedAs: [id] };
}
