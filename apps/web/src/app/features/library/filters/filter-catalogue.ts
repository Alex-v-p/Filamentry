/**
 * The one description of every filter: its name, its choices, its words and what it holds in the
 * address. The popovers, the panel, the phone sheet and the filters in use are all drawn from it,
 * in the order of board G33.
 */
import type { components } from '../../../core/api/generated/api';
import type { LibraryFilters } from '../data/library-filters';
import {
  ESTIMATE_WORDS,
  FIT_WORDS,
  LICENCE_WORDS,
  PART_WORDS,
  PRINTED_WORDS,
  PRINTER_WORDS,
  RESULT_WORDS,
  SIZE_WORDS,
  SOURCE_WORDS,
} from './filter-words';

export type CatalogueChoices = components['schemas']['CatalogueChoices'];

export type Choice = components['schemas']['filamentry__library__contracts_browse__Choice'] &
  Partial<Pick<components['schemas']['TagChoice'], 'automatic_origin'>>;

/** Filters with tick boxes: any number of values, one of them is enough (tags: all of them). */
export type ListField =
  | 'material'
  | 'colour'
  | 'tag'
  | 'collection'
  | 'maker'
  | 'source'
  | 'licence'
  | 'fit'
  | 'printer'
  | 'result'
  | 'estimate';

export type FilterId = ListField | 'maxg' | 'size' | 'parts' | 'printed';

/** The names of tags and collections, which the address holds by id. */
export interface FilterNames {
  tag: Readonly<Record<string, string>>;

  collection: Readonly<Record<string, string>>;
}

interface Described {
  id: FilterId;

  name: string;

  /** The names it has in the address, for the order in which filters were added. */
  addressNames: readonly (keyof LibraryFilters)[];
}

export interface ListDefinition extends Described {
  kind: 'list';

  id: ListField;

  choices: (answer: CatalogueChoices) => readonly Choice[];

  /** Fixed words per value; without them the server's label is shown. */
  words?: Readonly<Record<string, string>>;

  /** In "Find a tag" and "Show all 11 tags". */
  noun: { one: string; many: string };

  note?: string;
}

/** Radios, with a first one for "no filter". */
export interface SingleDefinition extends Described {
  kind: 'single';

  id: 'parts' | 'printed';

  anyWords: string;

  words: Readonly<Record<string, string>>;

  choices: (answer: CatalogueChoices) => readonly Choice[];
}

export interface GramsDefinition extends Described {
  kind: 'grams';
}

export interface SizeDefinition extends Described {
  kind: 'size';
}

export type FilterDefinition = ListDefinition | SingleDefinition | GramsDefinition | SizeDefinition;

export const FILTERS: readonly FilterDefinition[] = [
  list('material', 'Material', (answer) => answer.library.materials, 'material', 'materials'),
  list('colour', 'Colour', (answer) => answer.library.colours, 'colour', 'colours'),
  { kind: 'grams', id: 'maxg', name: 'Filament needed', addressNames: ['maxg'] },
  { kind: 'size', id: 'size', name: 'Size', addressNames: ['size', 'minmm', 'maxmm'] },
  {
    kind: 'single',
    id: 'parts',
    name: 'Number of parts',
    addressNames: ['parts'],
    anyWords: 'Any number',
    words: PART_WORDS,
    choices: (answer) => answer.library.part_counts,
  },
  {
    ...list('tag', 'Tags', (answer) => answer.library.tags, 'tag', 'tags'),
    note: 'Two tags picked: only models with both.',
  },
  list(
    'collection',
    'Collection',
    (answer) => answer.library.collections,
    'collection',
    'collections',
    { none: 'Not in a collection' },
  ),
  list('maker', 'Maker', (answer) => answer.library.creators, 'maker', 'makers'),
  list(
    'source',
    'Source',
    (answer) => answer.library.source_kinds,
    'source',
    'sources',
    SOURCE_WORDS,
  ),
  list(
    'licence',
    'Licence',
    (answer) => answer.library.licence_groups,
    'licence',
    'licences',
    LICENCE_WORDS,
  ),
  list('fit', 'Fit result', (answer) => answer.library.fits, 'result', 'results', FIT_WORDS),
  list(
    'printer',
    'Printed on',
    (answer) => answer.library.printers,
    'printer',
    'printers',
    PRINTER_WORDS,
  ),
  {
    kind: 'single',
    id: 'printed',
    name: 'Last printed',
    addressNames: ['printed'],
    anyWords: 'Any time',
    words: PRINTED_WORDS,
    choices: (answer) => answer.library.printed_within,
  },
  list(
    'result',
    'Last result',
    (answer) => answer.library.last_results,
    'result',
    'results',
    RESULT_WORDS,
  ),
  list(
    'estimate',
    'Estimate',
    (answer) => answer.estimates,
    'estimate',
    'estimates',
    ESTIMATE_WORDS,
  ),
];

function list(
  id: ListField,
  name: string,
  choices: ListDefinition['choices'],
  one: string,
  many: string,
  words?: Readonly<Record<string, string>>,
): ListDefinition {
  return { kind: 'list', id, name, addressNames: [id], choices, words, noun: { one, many } };
}

export function filterById(id: FilterId): FilterDefinition {
  return FILTERS.find((definition) => definition.id === id)!;
}

export function choiceWords(definition: ListDefinition, value: string, label?: string): string {
  if (definition.words?.[value]) {
    return definition.words[value];
  }

  if (value === 'unknown') {
    return 'Unknown';
  }

  // The address holds tags and collections by id, which is never shown.
  const isById = definition.id === 'tag' || definition.id === 'collection';

  return label ?? (isById ? definition.name : value);
}

/** `"Under 50 g"`; the sizes picked or typed, such as `"At least 20 mm"`. */
function sizeSummary({ size, minmm, maxmm }: LibraryFilters): string[] {
  const picked = size.map((value) => SIZE_WORDS[value]);

  if (minmm && maxmm) {
    return [...picked, `${minmm} to ${maxmm} mm`];
  }

  if (minmm) {
    return [...picked, `At least ${minmm} mm`];
  }

  return maxmm ? [...picked, `At most ${maxmm} mm`] : picked;
}

/** What this filter is set to, in words; empty while it is off. */
export function summaryOf(
  definition: FilterDefinition,
  filters: LibraryFilters,
  names: FilterNames,
): string[] {
  switch (definition.kind) {
    case 'grams':
      return filters.maxg ? [`Under ${filters.maxg} g`] : [];
    case 'size':
      return sizeSummary(filters);
    case 'single': {
      const value = filters[definition.id];

      return value ? [definition.words[value]] : [];
    }
    case 'list': {
      const values: readonly string[] = filters[definition.id];
      const named = definition.id === 'tag' || definition.id === 'collection';
      const known = named ? names[definition.id as 'tag' | 'collection'] : undefined;

      return values.map((value) => choiceWords(definition, value, known?.[value]));
    }
  }
}

/** The changes that switch this filter off. */
export function clearedFilter(definition: FilterDefinition): Partial<LibraryFilters> {
  switch (definition.kind) {
    case 'grams':
      return { maxg: '' };
    case 'size':
      return { size: [], minmm: '', maxmm: '' };
    case 'single':
      return { [definition.id]: '' };
    case 'list':
      return { [definition.id]: [] };
  }
}
