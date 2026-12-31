/**
 * Every name the address of a library page can hold (D1, "Address"), and how it reads them.
 * A filter value the server doesn't know is left out by it.
 */
import {
  FilterCodec,
  FilterValues,
  listFilter,
  oneFlag,
  shownFilter,
  textFilter,
} from '../../../core/data/url-filters';
import { MODELS_AT_ONCE, SortOrder } from './library-types';

export const SORT_ORDERS: readonly SortOrder[] = [
  'relevance',
  'recent',
  'last_printed',
  'added',
  'name',
  'least_filament',
];

/** A value of a list that only allows these; others are dropped. */
function choices<Choice extends string>(allowed: readonly Choice[]): FilterCodec<Choice[]> {
  return {
    fallback: [],
    read: (values) => values.filter((value): value is Choice => allowed.includes(value as Choice)),
    write: (value) => value,
  };
}

/** One of these, or nothing. */
function oneOf<Choice extends string>(allowed: readonly Choice[]): FilterCodec<Choice | ''> {
  return {
    fallback: '',
    read: (values) => allowed.find((choice) => choice === values[0]) ?? '',
    write: (value) => (value ? [value] : []),
  };
}

/** A positive number with at most one kind of decimal point, kept as text. */
function amount(): FilterCodec<string> {
  return {
    fallback: '',
    read: (values) => (/^\d{1,5}(\.\d{1,2})?$/.test(values[0] ?? '') ? values[0] : ''),
    write: (value) => (value ? [value] : []),
  };
}

/** `name`, or `-name` for the order turned round. */
function sortCodec(): FilterCodec<string> {
  return {
    fallback: '',
    read: (values) => {
      const value = values[0] ?? '';

      return SORT_ORDERS.includes(value.replace(/^-/, '') as SortOrder) ? value : '';
    },
    write: (value) => (value ? [value] : []),
    isOrder: true,
  };
}

export const LIBRARY_FILTERS = {
  q: textFilter(),
  fits: oneOf(['free', 'all']),
  loaded: oneFlag(),
  proven: oneFlag(),
  fav: oneFlag(),
  material: listFilter(),
  colour: listFilter(),
  tag: listFilter(),
  collection: listFilter(),
  maker: listFilter(),
  source: choices(['own_design', 'web_link', 'file_only', 'unknown']),
  licence: choices(['own_work', 'credit_maker', 'not_for_sale', 'unknown']),
  fit: choices(['fits', 'poor_or_failed', 'not_checked']),
  printer: listFilter(),
  result: choices(['good', 'partly_good', 'failed', 'cancelled', 'unknown', 'never']),
  estimate: choices(['slicer', 'entered', 'none']),
  size: choices(['s', 'm', 'l', 'unknown']),
  minmm: amount(),
  maxmm: amount(),
  maxg: amount(),
  parts: oneOf(['one', 'several']),
  printed: oneOf(['7', '30', 'older', 'never']),
  sort: sortCodec(),
  view: { ...oneOf(['grid', 'list']), isOrder: true },
  shown: shownFilter(MODELS_AT_ONCE),
  // A saved search whose filters were changed: the address then holds all of them.
  changed: { ...oneFlag(), isOrder: true },
};

export type LibraryFilters = FilterValues<typeof LIBRARY_FILTERS>;

/** The names that narrow a list, so what "Clear all" empties. */
export const NARROWING_NAMES = [
  'fits',
  'loaded',
  'proven',
  'fav',
  'material',
  'colour',
  'tag',
  'collection',
  'maker',
  'source',
  'licence',
  'fit',
  'printer',
  'result',
  'estimate',
  'size',
  'minmm',
  'maxmm',
  'maxg',
  'parts',
  'printed',
] as const satisfies readonly (keyof LibraryFilters)[];

export function emptyFilters(): Partial<LibraryFilters> {
  return Object.fromEntries(
    NARROWING_NAMES.map((name) => [name, LIBRARY_FILTERS[name].fallback]),
  ) as Partial<LibraryFilters>;
}

export function isNarrowed(filters: LibraryFilters): boolean {
  return NARROWING_NAMES.some((name) => {
    const value = filters[name];

    return Array.isArray(value) ? value.length > 0 : Boolean(value);
  });
}
