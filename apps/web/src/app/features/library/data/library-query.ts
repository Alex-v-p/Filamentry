/** What a library page asks: the list, its filters and its order, as the API takes them. */
import type { paths } from '../../../core/api/generated/api';
import type { LibraryFilters } from './library-filters';
import type { LibraryPlace, SavedFilters, SortOrder } from './library-types';

export type CatalogueQuery = NonNullable<
  paths['/api/v1/catalogue/models']['get']['parameters']['query']
>;

export interface LibraryOrder {
  order: SortOrder;

  reversed: boolean;
}

export interface LibraryQuestion {
  place: LibraryPlace;

  filters: LibraryFilters;

  order: LibraryOrder;
}

/** `collection=none` in the address: the models that are in no collection. */
export const NO_COLLECTION = 'none';

/** The query of every catalogue route; the list adds `limit` and `offset`. */
export function catalogueQuery({ place, filters, order }: LibraryQuestion): CatalogueQuery {
  const collections = filters.collection.filter((id) => id !== NO_COLLECTION);

  return {
    text: filters.q.trim() || null,
    materials: filters.material,
    colours: filters.colour,
    tag_ids: filters.tag,
    // The collection that is open is the list itself.
    collection_ids: place.kind === 'collection' ? [place.id] : collections,
    without_collection: filters.collection.includes(NO_COLLECTION),
    creators: filters.maker,
    source_kinds: filters.source,
    licence_groups: filters.licence,
    // "Proven fit" is the choice "fits" of the fit result.
    fits: filters.proven ? ['fits'] : filters.fit,
    printers: filters.printer,
    last_results: filters.result,
    estimates: filters.estimate,
    printed_within: filters.printed || null,
    sizes: filters.size,
    min_size_mm: filters.minmm || null,
    max_size_mm: filters.maxmm || null,
    max_grams: filters.maxg || null,
    part_count: filters.parts || null,
    fits_on_hand: filters.fits || null,
    loaded_only: filters.loaded,
    favourites_only: filters.fav || place.kind === 'favourites',
    recent_only: place.kind === 'recent',
    // "Recently opened" has its own fixed order.
    sort: place.kind === 'recent' ? 'recent' : order.order,
    reverse: place.kind === 'recent' ? false : order.reversed,
  };
}

/** A saved search as the address would write it. */
export function filtersFromSaved(saved: SavedFilters): Partial<LibraryFilters> {
  return {
    q: saved.text ?? '',
    material: saved.materials,
    colour: saved.colours,
    tag: saved.tag_ids,
    collection: saved.without_collection
      ? [...saved.collection_ids, NO_COLLECTION]
      : saved.collection_ids,
    maker: saved.creators,
    source: saved.source_kinds,
    licence: saved.licence_groups,
    fit: saved.fits,
    printer: saved.printers,
    result: saved.last_results,
    estimate: saved.estimates,
    printed: saved.printed_within ?? '',
    size: saved.sizes,
    minmm: saved.min_size_mm ?? '',
    maxmm: saved.max_size_mm ?? '',
    maxg: saved.max_grams ?? '',
    parts: saved.part_count ?? '',
    fits: saved.fits_on_hand ?? '',
    loaded: saved.loaded_only,
    fav: saved.favourites_only,
    sort: saved.sort ? `${saved.reverse ? '-' : ''}${saved.sort}` : '',
  };
}
