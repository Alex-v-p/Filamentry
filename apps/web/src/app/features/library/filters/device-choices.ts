/**
 * The choices of the filters without a connection, made from the models on this device (D1,
 * "Loading, errors, connection"). The number behind a choice is what the offline list would show.
 */
import type { StoredLibrary } from '../data/device-storage';
import type { LibraryFilters } from '../data/library-filters';
import { LibraryQuestion, NO_COLLECTION } from '../data/library-query';
import type { ModelSummary } from '../data/library-types';
import { offlineView } from '../data/offline-view';
import type { CatalogueChoices, Choice } from './filter-catalogue';
import {
  ESTIMATE_WORDS,
  FIT_WORDS,
  PART_WORDS,
  PRINTED_WORDS,
  RESULT_WORDS,
  SIZE_WORDS,
} from './filter-words';

export interface DeviceChoices {
  choices: CatalogueChoices;

  /** False while the picks ask for something that nothing kept can answer. */
  isCounted: boolean;
}

/** A value and the server's name for it; fixed words of the filters replace the name. */
type Named = readonly [value: string, label: string];

const ALPHABETICAL = new Intl.Collator('nl', { numeric: true, sensitivity: 'base' });

/** Each value once, A to Z, with "unknown" last. */
function named(pairs: readonly Named[]): Named[] {
  return [...new Map(pairs).entries()].sort(
    ([firstValue, first], [secondValue, second]) =>
      Number(firstValue === 'unknown') - Number(secondValue === 'unknown') ||
      ALPHABETICAL.compare(first, second),
  );
}

/** The values that the kept models have for something that is its own name. */
function valuesOf(
  models: readonly ModelSummary[],
  read: (model: ModelSummary) => readonly (string | null | undefined)[],
): Named[] {
  return named(models.flatMap(read).map((value) => [value ?? 'unknown', value ?? 'unknown']));
}

function fixed(words: Record<string, string>): Named[] {
  return Object.entries(words);
}

/** The address holds tags by id; the kept models name them. */
function tagsOf(copy: StoredLibrary): Named[] {
  const used = new Set(copy.models.flatMap((model) => model.tags));

  return named(Object.entries(copy.tags).filter(([, name]) => used.has(name)));
}

function collectionsOf(models: readonly ModelSummary[]): Named[] {
  const collections = named(
    models.flatMap((model) => model.collections.map((one): Named => [one.id, one.name])),
  );
  const isAnyOutside = models.some((model) => model.collections.length === 0);

  return isAnyOutside ? [...collections, [NO_COLLECTION, 'Not in a collection']] : collections;
}

export function deviceChoices(copy: StoredLibrary, question: LibraryQuestion): DeviceChoices {
  const { models } = copy;
  const view = offlineView(copy, question);
  const picked = question.filters;

  const matching = (changes: Partial<LibraryFilters>) =>
    offlineView(copy, { ...question, filters: { ...picked, ...changes } });

  /** The number with this filter set to the choice, while the other filters stay. */
  const counted = (
    values: readonly Named[],
    changes: (value: string) => Partial<LibraryFilters>,
  ): Choice[] =>
    values.map(([value, label]) => ({
      value,
      label,
      count: matching(changes(value)).models.length,
    }));

  // Without a kept answer for an estimate its number isn't known, so it isn't offered.
  const keptEstimates = fixed(ESTIMATE_WORDS).filter(
    ([value]) => !matching({ estimate: [value] as LibraryFilters['estimate'] }).missing,
  );

  const choices: CatalogueChoices = {
    total: view.models.length,
    on_hand: null,
    estimates: counted(keptEstimates, (value) => ({
      estimate: [value] as LibraryFilters['estimate'],
    })),
    library: {
      total: view.models.length,
      materials: counted(
        valuesOf(models, (model) => model.filaments.map((filament) => filament.material)),
        (value) => ({ material: [value] }),
      ),
      colours: counted(
        valuesOf(models, (model) => model.filaments.map((filament) => filament.colour_name)),
        (value) => ({ colour: [value] }),
      ),
      // Two tags mean a model has both, so a tag is counted on top of the picked ones.
      tags: counted(tagsOf(copy), (value) => ({ tag: [...new Set([...picked.tag, value])] })),
      collections: counted(collectionsOf(models), (value) => ({ collection: [value] })),
      creators: counted(
        valuesOf(models, (model) => [model.creator]),
        (value) => ({ maker: [value] }),
      ),
      source_kinds: counted(
        valuesOf(models, (model) => [model.source_kind]),
        (value) => ({ source: [value] as LibraryFilters['source'] }),
      ),
      licence_groups: counted(
        valuesOf(models, (model) => [model.licence_group]),
        (value) => ({ licence: [value] as LibraryFilters['licence'] }),
      ),
      fits: counted(fixed(FIT_WORDS), (value) => ({
        fit: [value] as LibraryFilters['fit'],
        proven: false,
      })),
      printers: counted(
        valuesOf(models, (model) => [model.last_print?.printer_name]),
        (value) => ({ printer: [value] }),
      ),
      last_results: counted(fixed(RESULT_WORDS), (value) => ({
        result: [value] as LibraryFilters['result'],
      })),
      printed_within: counted(fixed(PRINTED_WORDS), (value) => ({
        printed: value as LibraryFilters['printed'],
      })),
      sizes: counted(fixed(SIZE_WORDS), (value) => ({ size: [value] as LibraryFilters['size'] })),
      part_counts: counted(fixed(PART_WORDS), (value) => ({
        parts: value as LibraryFilters['parts'],
      })),
    },
  };

  return { choices, isCounted: !view.missing };
}
