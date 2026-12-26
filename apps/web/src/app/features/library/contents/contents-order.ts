/** Which collections and saved searches the contents list shows, and in which order. */
import type { CollectionInfo } from '../data/library-types';

export const MOST_COLLECTIONS = 7;

export const MOST_SEARCHES = 5;

const NAMES = new Intl.Collator('nl', { numeric: true, sensitivity: 'base' });

export function orderedByName<Item extends { name: string }>(items: readonly Item[]): Item[] {
  return [...items].sort((first, second) => NAMES.compare(first.name, second.name));
}

/** More than 7: the 7 used last, A to Z. */
export function shownCollections(
  collections: readonly CollectionInfo[],
  showsAll: boolean,
): CollectionInfo[] {
  if (showsAll || collections.length <= MOST_COLLECTIONS) {
    return orderedByName(collections);
  }

  const usedLast = [...collections].sort(
    (first, second) => Date.parse(second.last_used_at) - Date.parse(first.last_used_at),
  );

  return orderedByName(usedLast.slice(0, MOST_COLLECTIONS));
}
