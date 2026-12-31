/** The name of the list that is open. */
import type { CatalogueContents, LibraryPlace, SavedSearch } from '../data/library-types';

export function listTitle(
  place: LibraryPlace,
  contents: CatalogueContents | null,
  savedSearch: SavedSearch | null,
): string {
  switch (place.kind) {
    case 'favourites':
      return 'Favourites';
    case 'recent':
      return 'Recently opened';
    case 'collection':
      return (
        contents?.collections.find((collection) => collection.id === place.id)?.name ?? 'Collection'
      );
    case 'search':
      return savedSearch?.name ?? 'Saved search';
    default:
      return 'All models';
  }
}

/** How many models the server counted in that list; null while unknown. */
export function countOfList(
  place: LibraryPlace,
  contents: CatalogueContents | null,
): number | null {
  if (!contents) {
    return null;
  }

  switch (place.kind) {
    case 'favourites':
      return contents.counts.favourites;
    case 'recent':
      return contents.counts.recently_opened;
    case 'collection':
      return contents.collections.find((collection) => collection.id === place.id)?.models ?? null;
    case 'search':
      return contents.saved_searches.find((search) => search.id === place.id)?.models ?? null;
    default:
      return contents.counts.all_models;
  }
}
