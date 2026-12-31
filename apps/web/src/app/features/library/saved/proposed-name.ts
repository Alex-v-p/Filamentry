/** The name "Save this search" proposes: the words, then the filters, cut at 60 (D1). */
import type { LibraryQuestion } from '../data/library-query';
import { LONGEST_NAME } from '../tags/name-form';

export interface FilterNames {
  tags: ReadonlyMap<string, string>;

  collections: ReadonlyMap<string, string>;
}

export function proposedName({ filters }: LibraryQuestion, names: FilterNames): string {
  const words = [
    filters.q.trim(),
    ...filters.colour,
    ...filters.material,
    ...filters.tag.map((id) => names.tags.get(id) ?? ''),
    ...filters.collection.map((id) => names.collections.get(id) ?? ''),
    ...filters.maker,
    filters.maxg ? `under ${filters.maxg} g` : '',
    filters.proven ? 'proven fit' : '',
    filters.fits ? 'fits filament on hand' : '',
    filters.fav ? 'favourites' : '',
  ].filter(Boolean);
  const name = words.join(' ');

  return (name.charAt(0).toUpperCase() + name.slice(1)).slice(0, LONGEST_NAME).trim();
}
