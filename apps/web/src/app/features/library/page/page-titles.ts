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
