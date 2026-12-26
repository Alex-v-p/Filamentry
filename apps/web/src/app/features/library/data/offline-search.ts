/**
 * The library's search, filters and order on the models kept on this device, for when
 * Filamentry can't be reached. Nothing is worked out that only the server knows.
 */
import type { LibraryFilters } from './library-filters';
import type { LibraryQuestion } from './library-query';
import { NO_COLLECTION } from './library-query';
import type { ModelSummary } from './library-types';

const RECENT_COUNT = 30;

const DAY_MS = 86_400_000;

const NAMES = new Intl.Collator('nl', { numeric: true, sensitivity: 'base' });

function plain(text: string): string {
  return text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
}

function searchedText(model: ModelSummary): string {
  const filaments = model.filaments.flatMap((filament) => [
    filament.material,
    filament.colour_name,
  ]);
  const collections = model.collections.map((collection) => collection.name);
  // Not in every server's answer yet; search by them as soon as they are there.
  const { other_names = [] } = model as ModelSummary & { other_names?: readonly string[] };

  return plain([model.name, ...other_names, ...model.tags, ...collections, ...filaments].join(' '));
}

/** The longest side decides: up to 50 mm, up to 100 mm, larger. */
function sizeClass(longest: number | null): string {
  if (longest === null) {
    return 'unknown';
  }

  return longest <= 50 ? 's' : longest <= 100 ? 'm' : 'l';
}

function longestSide(model: ModelSummary): number | null {
  const size = model.size_mm;

  return size ? Math.max(Number(size.x), Number(size.y), Number(size.z)) : null;
}

/**
 * As the server's filter "Fit" does, from what a model says about itself: a needed part without a
 * fitting revision counts as bad when any of its revisions failed or fits poorly.
 *
 * ASSUMPTION(list-fit-state): the model doesn't carry the server's own answer. `trouble` ends with
 * a later good print, which the filter doesn't look at, so in that case the two can differ.
 */
export function fitChoice(model: ModelSummary): 'fits' | 'poor_or_failed' | 'not_checked' {
  if (model.proven) {
    return 'fits';
  }

  const isBad = model.standing.in_use.some(
    (part) => part.fit !== 'fit_confirmed' && !!part.trouble,
  );

  return isBad ? 'poor_or_failed' : 'not_checked';
}

/** A model without any known filament has an unknown material and colour, as on the server. */
export function filamentValues(
  model: ModelSummary,
  name: 'material' | 'colour_name',
): readonly (string | null)[] {
  return model.filaments.length > 0 ? model.filaments.map((filament) => filament[name]) : [null];
}

/** Never printed is known; only a print on a printer without a name is unknown. */
function printerOf(model: ModelSummary): string {
  return model.last_print ? (model.last_print.printer_name ?? 'unknown') : 'never';
}

/** The moments that "Last printed" counts from: demo prints go by the recording's clock. */
export interface Moments {
  now: number;

  demoNow: number;
}

function printedMatches(model: ModelSummary, within: string, moments: Moments): boolean {
  const now = model.last_print?.simulated ? moments.demoNow : moments.now;
  const printedAt = model.last_print?.finished_at;

  if (!printedAt) {
    return within === 'never';
  }

  const days = (now - Date.parse(printedAt)) / DAY_MS;

  return within === 'older' ? days > 30 : within !== 'never' && days <= Number(within);
}

/**
 * Every filter of one question that a model itself answers, with several values meaning "one of
 * these". The filters about filament and grams need kept answers, see `offline-view.ts`.
 */
function matches(
  model: ModelSummary,
  question: LibraryQuestion,
  tags: Record<string, string>,
  moments: Moments,
): boolean {
  const { filters, place } = question;
  const oneOf = (wanted: readonly string[], values: readonly (string | null | undefined)[]) =>
    wanted.length === 0 || values.some((value) => wanted.includes(value ?? 'unknown'));
  const words = plain(filters.q).split(/\s+/).filter(Boolean);
  const text = searchedText(model);
  const ids = model.collections.map((collection) => collection.id);
  const collections = place.kind === 'collection' ? [place.id] : filters.collection;
  const longest = longestSide(model);

  return (
    words.every((word) => text.includes(word)) &&
    ((place.kind !== 'favourites' && !filters.fav) || model.favourite) &&
    (collections.length === 0 ||
      ids.some((id) => collections.includes(id)) ||
      (collections.includes(NO_COLLECTION) && ids.length === 0)) &&
    (filters.tag.length === 0 || filters.tag.every((id) => model.tags.includes(tags[id]))) &&
    oneOf(filters.material, filamentValues(model, 'material')) &&
    oneOf(filters.colour, filamentValues(model, 'colour_name')) &&
    oneOf(filters.maker, [model.creator]) &&
    oneOf(filters.source, [model.source_kind]) &&
    oneOf(filters.licence, [model.licence_group]) &&
    (!filters.proven || model.proven) &&
    oneOf(filters.fit, [fitChoice(model)]) &&
    oneOf(filters.printer, [printerOf(model)]) &&
    oneOf(filters.result, [model.standing.last_result ?? 'never']) &&
    (!filters.printed || printedMatches(model, filters.printed, moments)) &&
    oneOf(filters.size, [sizeClass(longest)]) &&
    (!filters.minmm || (longest !== null && longest >= Number(filters.minmm))) &&
    (!filters.maxmm || (longest !== null && longest <= Number(filters.maxmm))) &&
    (!filters.parts || (filters.parts === 'one') === model.standing.needed_parts <= 1)
  );
}

/** A later moment first; unknown stays last, also when the order is turned round. */
function byMoment(
  first: string | null | undefined,
  second: string | null | undefined,
  direction: number,
): number {
  if (!first || !second) {
    return Number(!first) - Number(!second);
  }

  return (Date.parse(second) - Date.parse(first)) * direction;
}

/** The least first; unknown stays last, also when the order is turned round. */
function byGrams(first: string | undefined, second: string | undefined, direction: number): number {
  if (first === undefined || second === undefined) {
    return Number(first === undefined) - Number(second === undefined);
  }

  return (Number(first) - Number(second)) * direction;
}

function compare(
  first: ModelSummary,
  second: ModelSummary,
  question: LibraryQuestion,
  grams: Record<string, string>,
): number {
  const direction = question.order.reversed ? -1 : 1;
  const byName = NAMES.compare(first.name, second.name);
  const added = byMoment(first.added_at, second.added_at, 1);

  switch (question.order.order) {
    case 'least_filament':
      return byGrams(grams[first.id], grams[second.id], direction) || byName;
    case 'name':
      return byName * direction || added;
    case 'added':
      return byMoment(first.added_at, second.added_at, direction) || byName;
    case 'last_printed':
      return (
        byMoment(first.last_print?.finished_at, second.last_print?.finished_at, direction) || byName
      );
    default:
      return byMoment(first.last_opened_at, second.last_opened_at, direction) || added;
  }
}

export function searchCopy(
  models: readonly ModelSummary[],
  question: LibraryQuestion,
  tags: Record<string, string>,
  grams: Record<string, string> = {},
  moments: Moments = { now: Date.now(), demoNow: Date.now() },
): ModelSummary[] {
  const listed =
    question.place.kind === 'recent'
      ? models
          .filter((model) => model.last_opened_at)
          .sort((first, second) => byMoment(first.last_opened_at, second.last_opened_at, 1))
          .slice(0, RECENT_COUNT)
      : [...models].sort((first, second) => compare(first, second, question, grams));

  return listed.filter((model) => matches(model, question, tags, moments));
}
