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

  return plain([model.name, ...model.tags, ...collections, ...filaments].join(' '));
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

function fitChoice(model: ModelSummary): string {
  if (model.proven) {
    return 'fits';
  }

  const { parts_failed, parts_poor_fit, failed_unknown_contents } = model.standing;

  return parts_failed || parts_poor_fit || failed_unknown_contents
    ? 'poor_or_failed'
    : 'not_checked';
}

function printedMatches(model: ModelSummary, within: string, now: number): boolean {
  const printedAt = model.last_print?.finished_at;

  if (!printedAt) {
    return within === 'never';
  }

  const days = (now - Date.parse(printedAt)) / DAY_MS;

  return within === 'older' ? days > 30 : within !== 'never' && days <= Number(within);
}

/**
 * Filters about filament, which the device keeps no answer for. A model that can't be told never
 * counts as fitting, so nothing is listed under them.
 *
 * ASSUMPTION(offline-facts): until the device keeps the last fit and gram answer per model (D1,
 * "Can't reach Filamentry"), saying that these filters need a connection is enough.
 */
export function needsConnection({ fits, loaded, maxg, estimate }: LibraryFilters): boolean {
  return Boolean(fits || loaded || maxg || estimate.length);
}

/** Every filter of one question, with several values meaning "one of these". */
function matches(
  model: ModelSummary,
  question: LibraryQuestion,
  tags: Record<string, string>,
  now: number,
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
    oneOf(
      filters.material,
      model.filaments.map((filament) => filament.material),
    ) &&
    oneOf(
      filters.colour,
      model.filaments.map((filament) => filament.colour_name),
    ) &&
    oneOf(filters.maker, [model.creator]) &&
    oneOf(filters.source, [model.source_kind]) &&
    oneOf(filters.licence, [model.licence_group]) &&
    (!filters.proven || model.proven) &&
    oneOf(filters.fit, [fitChoice(model)]) &&
    oneOf(filters.printer, [model.last_print?.printer_name]) &&
    oneOf(filters.result, [model.standing.last_result ?? 'never']) &&
    (!filters.printed || printedMatches(model, filters.printed, now)) &&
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
  now = Date.now(),
): ModelSummary[] {
  if (needsConnection(question.filters)) {
    return [];
  }

  const listed =
    question.place.kind === 'recent'
      ? models
          .filter((model) => model.last_opened_at)
          .sort((first, second) => byMoment(first.last_opened_at, second.last_opened_at, 1))
          .slice(0, RECENT_COUNT)
      : [...models].sort((first, second) => compare(first, second, question, grams));

  return listed.filter((model) => matches(model, question, tags, now));
}
