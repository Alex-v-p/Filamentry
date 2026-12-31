/**
 * The words of the search results: titles, reasons and filters to remove (D1, "Search"). The
 * server decides the layout, the reasons and the corrected word; this only says them.
 */
import type { components } from '../../../core/api/generated/api';
import type { LibraryFilters } from '../data/library-filters';
import type { SearchOutcome, TextRange } from '../data/library-types';

type Schemas = components['schemas'];

export type Reason = Schemas['Reason'];

export type WithoutFilter = Schemas['WithoutFilter'];

export type FilterChoices = Schemas['FilterChoices'];

export interface Phrase {
  text: string;

  ranges: TextRange[];
}

/**
 * What stands in front of the matched text.
 *
 * ASSUMPTION(reason-words): D1 gives "Tagged cable", "Matched on its name" and "Also called
 * network cable", and "the same form for the other fields". The others are worded the same way.
 */
const REASON_PREFIX: Record<string, string> = {
  alias: 'Also called ',
  part: 'Part ',
  tag: 'Tagged ',
  material: 'Material ',
  notes: 'Note: ',
  file: 'File ',
  creator: 'Maker ',
  source: 'Source ',
  licence: 'Licence ',
};

/** The fields as the line under the title names them. */
const FIELD_NAMES: Record<string, string> = {
  name: 'name',
  alias: 'other names',
  part: 'part names',
  tag: 'tags',
  material: 'material',
  notes: 'notes',
  file: 'file names',
  creator: 'maker',
  source: 'source',
  licence: 'licence',
};

export function reasonPhrase(reason: Reason): Phrase {
  if (reason.field === 'name') {
    return { text: 'Matched on its name', ranges: [] };
  }

  const prefix = REASON_PREFIX[reason.field] ?? '';
  const ranges = reason.ranges.map(({ start, end }) => ({
    start: start + prefix.length,
    end: end + prefix.length,
  }));

  return { text: `${prefix}${reason.text}`, ranges };
}

/** `"split"`, `"split and wall"`, `"name, tags and material"`. */
export function listWords(words: readonly string[]): string {
  if (words.length < 2) {
    return words.join('');
  }

  return `${words.slice(0, -1).join(', ')} and ${words[words.length - 1]}`;
}

export function matchedLine(fields: readonly string[]): string | null {
  const names = fields.map((field) => FIELD_NAMES[field]).filter(Boolean);

  return names.length === 0 ? null : `Matched on ${listWords(names)}.`;
}

const models = (count: number) => `${count} ${count === 1 ? 'model' : 'models'}`;

export function resultsTitle(
  outcome: SearchOutcome | null,
  total: number,
  words: string,
  isPhone: boolean,
): string {
  if (total === 0) {
    return `Nothing matches “${words}”`;
  }

  if (outcome?.layout === 'one') {
    if (isPhone || total === 1) {
      return '1 match';
    }

    return `1 strong match, ${total - 1} related`;
  }

  if (outcome?.layout === 'some_words') {
    return `${models(total)} with some of your words`;
  }

  return `${models(total)} with “${words}”`;
}

/** `Nothing matches “ethernt”, so this shows “ethernet”`. */
export function correctionLine(corrections: SearchOutcome['corrections']): string | null {
  if (corrections.length === 0) {
    return null;
  }

  const typed = listWords(corrections.map((correction) => `“${correction.typed}”`));
  const used = listWords(corrections.map((correction) => `“${correction.used}”`));

  return `Nothing matches ${typed}, so this shows ${used}.`;
}

export interface FilterRemoval {
  /** What the button says: `Remove “Black”`. */
  label: string;

  changes: Partial<LibraryFilters>;
}

/** The choices of each filter of the API's query, to name what a filter holds. */
const CHOICES: Record<string, keyof FilterChoices> = {
  materials: 'materials',
  colours: 'colours',
  tag_ids: 'tags',
  collection_ids: 'collections',
  creators: 'creators',
  source_kinds: 'source_kinds',
  licence_groups: 'licence_groups',
  fits: 'fits',
  printers: 'printers',
  last_results: 'last_results',
  printed_within: 'printed_within',
  sizes: 'sizes',
  part_count: 'part_counts',
};

/** Which names of the address each filter of the API's query stands for. */
const ADDRESS_NAMES: Record<string, readonly (keyof LibraryFilters)[]> = {
  materials: ['material'],
  colours: ['colour'],
  sizes: ['size', 'minmm', 'maxmm'],
  part_count: ['parts'],
  tag_ids: ['tag'],
  collection_ids: ['collection'],
  creators: ['maker'],
  source_kinds: ['source'],
  licence_groups: ['licence'],
  fits: ['fit', 'proven'],
  printers: ['printer'],
  printed_within: ['printed'],
  last_results: ['result'],
  favourites_only: ['fav'],
};

function emptied(name: keyof LibraryFilters, filters: LibraryFilters): unknown {
  const value = filters[name];

  if (Array.isArray(value)) {
    return [];
  }

  return typeof value === 'boolean' ? false : '';
}

/** The labels of the chosen values: `Black`, `PETG or PLA`. */
function chosenLabels(
  one: WithoutFilter,
  filters: LibraryFilters,
  choices: FilterChoices | null,
): string {
  if (one.filter === 'favourites_only') {
    return 'Favourites';
  }

  const list = choices?.[CHOICES[one.filter]];
  const names = ADDRESS_NAMES[one.filter] ?? [];
  const chosen = one.value
    ? [one.value]
    : names.flatMap((name) => [filters[name]].flat()).filter((value) => typeof value === 'string');
  const labels = chosen
    .filter((value) => value !== '')
    .map((value) => {
      const choice = Array.isArray(list) ? list.find((entry) => entry.value === value) : undefined;

      return choice?.label ?? String(value);
    });

  return labels.join(' or ') || (filters.proven ? 'Proven fit' : 'filter');
}

export function filterRemoval(
  one: WithoutFilter,
  filters: LibraryFilters,
  choices: FilterChoices | null,
): FilterRemoval {
  const changes: Record<string, unknown> = {};

  for (const name of ADDRESS_NAMES[one.filter] ?? []) {
    changes[name] = emptied(name, filters);
  }

  // Two tags are two filters: each goes by itself.
  if (one.filter === 'tag_ids' && one.value) {
    changes['tag'] = filters.tag.filter((id) => id !== one.value);
  }

  return {
    label: `Remove “${chosenLabels(one, filters, choices)}”`,
    changes: changes as Partial<LibraryFilters>,
  };
}

/**
 * The text of "Search without the filter" (D1, "Nothing found"). `withoutThem` is how many models
 * match without any filter; `suggestedTag` is the word a suggested tag says.
 *
 * ASSUMPTION(one-filter-words): D1's example is a colour. For another single filter it says
 * "models with this filter".
 */
export function withoutFilterText(
  filters: readonly WithoutFilter[],
  choices: FilterChoices | null,
  chosen: LibraryFilters,
  withoutThem: number,
  suggestedTag: string | null,
): string {
  const [first] = filters;
  const isOne = filters.length === 1;
  let looked = 'You only looked in models with these filters.';

  if (isOne) {
    const labels = filterRemoval(first, chosen, choices).label.slice('Remove “'.length, -1);

    if (first.filter === 'colours') {
      looked = `You only looked in ${labels.toLowerCase()} models.`;
    } else if (first.filter === 'materials') {
      looked = `You only looked in ${labels} models.`;
    } else {
      looked = 'You only looked in models with this filter.';
    }
  }

  const without = isOne ? 'Without that filter' : 'Without them';

  if (withoutThem > 0) {
    const verb = withoutThem === 1 ? 'matches' : 'match';

    return `${looked} ${without} ${models(withoutThem)} ${verb}.`;
  }

  const tag = suggestedTag ? `, but one suggested tag says “${suggestedTag}”` : '';

  return `${looked} ${without} there’s still no exact match${tag}.`;
}
