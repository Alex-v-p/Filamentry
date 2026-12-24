/**
 * Sorting, searching and filtering the rows that are already here, for while the server can't be reached (D0,
 * "Offline"). No grams are worked out: rows keep the server's figures, and what only the server can
 * tell (which spools are planned, when one was added) comes from an answer it gave in that order.
 */
import type { FilamentList, FilamentView, ShownList } from './filament-types';
import type { SpoolRow } from './held-rows';
import { ListView, Sort, isNarrowed, viewFromQuery } from './list-address';

/** An answer that holds every row of its question. */
export interface LoadedList {
  question: FilamentView;

  list: FilamentList;

  /** Milliseconds since 1970. */
  receivedAt: number;
}

export interface LocalList {
  list: ShownList;

  /** When its rows were received, for saying how old they are. */
  receivedAt: number;
}

/** Without a connection, or when the latest request didn't reach the server. */
export function isUnreachable(
  isOffline: boolean,
  problem: { isConnectionProblem: boolean } | null,
): boolean {
  return isOffline || !!problem?.isConnectionProblem;
}

export function hasAllRows(list: FilamentList): boolean {
  return list.items.length === list.total;
}

/**
 * The answer for `wanted` out of the lists loaded before, newest last; null when the rows or their
 * order aren't all here.
 */
export function localList(wanted: ListView, loaded: readonly LoadedList[]): LocalList | null {
  const newestFirst = [...loaded].reverse();
  const base = newestFirst.find((one) => holdsRowsFor(one, wanted));

  if (!base) {
    return null;
  }

  const held = viewFromQuery(base.question);

  // With the same filters the server has applied them already.
  const isFilteredHere = !hasSameFilters(held, wanted);

  const rows = base.list.items.filter(
    (row) => isFound(row, wanted.q) && (!isFilteredHere || passesFilters(row, wanted)),
  );
  const items = inOrder(rows, wanted.sort, newestFirst);

  if (!items) {
    return null;
  }

  // A used up spool has nothing free, needs no weighing and is in no slot.
  const leavesNoUsedUp = wanted.free !== null || wanted.needs || wanted.loaded;
  const usedUp = leavesNoUsedUp
    ? []
    : base.list.used_up.filter(
        (row) => isFound(row, wanted.q) && (!isFilteredHere || isOfKind(row, wanted)),
      );
  const samples = items.filter((row) => row.spool.is_demo).length;
  const isNarrowedHere = isFilteredHere || held.q !== wanted.q;

  // Which used up spools a search or filter leaves is only known with their rows.
  const hasUsedUpRows = held.usedup || base.list.used_up_count === 0;
  let usedUpCount: number | null = base.list.used_up_count;

  if (leavesNoUsedUp) {
    usedUpCount = 0;
  } else if (isNarrowedHere) {
    usedUpCount = hasUsedUpRows ? usedUp.length : null;
  }

  const list: ShownList = {
    ...base.list,
    items,
    total: items.length,
    matching: base.list.counts_own_only ? items.length - samples : items.length,
    matching_samples: samples,
    // Only the server adds up grams.
    free_total: null,
    used_up: usedUp,
    used_up_count: usedUpCount,
  };

  return { list, receivedAt: base.receivedAt };
}

/** The same filters or none, and no search or the same one. */
function holdsRowsFor({ question, list }: LoadedList, wanted: ListView): boolean {
  const held = viewFromQuery(question);
  const isUnfiltered = !isNarrowed({ ...held, q: '' });
  const canFilter =
    hasSameFilters(held, wanted) || (isUnfiltered && knowsColours(list, wanted.colour));

  return canFilter && (held.q === '' || held.q === wanted.q) && (held.usedup || !wanted.usedup);
}

function hasSameFilters(first: ListView, second: ListView): boolean {
  const filtersOf = ({ material, colour, free, needs, loaded }: ListView) =>
    JSON.stringify({ material, colour, free, needs, loaded });

  return filtersOf(first) === filtersOf(second);
}

/**
 * The server names a colour that only has a code after the nearest swatch, and doesn't send that
 * name with the row. A colour filter can't be worked out here while there is such a spool.
 */
function knowsColours(list: FilamentList, wantedColours: readonly string[]): boolean {
  return (
    wantedColours.length === 0 ||
    [...list.items, ...list.used_up].every(
      ({ spool }) => !!spool.colour_name?.trim() || !spool.colour_hex,
    )
  );
}

/** As the server filters: one of the materials, and one of the colours, capitals ignored. */
function isOfKind({ spool }: Pick<SpoolRow, 'spool'>, { material, colour }: ListView): boolean {
  const isOneOf = (value: string | null, wanted: readonly string[]) => {
    const written = (value ?? '').trim().replace(/\s+/g, ' ').toLowerCase();

    return wanted.length === 0 || wanted.some((one) => one.toLowerCase() === written);
  };

  return isOneOf(spool.material, material) && isOneOf(spool.colour_name, colour);
}

function passesFilters(row: SpoolRow, wanted: ListView): boolean {
  const { free_g: freeGrams, short_g: shortGrams } = row.amount;

  // Compared with the grams that are shown, rounded down; unknown and short spools are left out.
  const hasEnoughFree =
    wanted.free === null ||
    (freeGrams !== null &&
      !Number(shortGrams ?? 0) &&
      Math.floor(Number(freeGrams)) >= Number(wanted.free));

  return (
    isOfKind(row, wanted) &&
    hasEnoughFree &&
    (!wanted.needs || row.needs_weighing) &&
    (!wanted.loaded || row.slot !== null)
  );
}

/** As the server searches: every word somewhere, in any order, and "b05" finds B-05. */
function isFound(row: Pick<SpoolRow, 'spool' | 'brand'>, q: string): boolean {
  const { label, material, colour_name: colour, code } = row.spool;
  const searched = [label, material, colour, row.brand, code].filter(Boolean).join(' ');
  const shortCode = (code ?? '').replace('-', '').toLowerCase();

  return q
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every(
      (word) => searched.toLowerCase().includes(word) || shortCode.includes(word.replace('-', '')),
    );
}

function compareNames(first: SpoolRow, second: SpoolRow): number {
  const a = `${first.spool.label.toLowerCase()}\n${first.spool.code ?? ''}`;
  const b = `${second.spool.label.toLowerCase()}\n${second.spool.code ?? ''}`;

  return a < b ? -1 : a > b ? 1 : 0;
}

/** Unknown comes last in both directions, equal amounts by name (D0, "Lists"). */
function byAmount(amountOf: (row: SpoolRow) => string | null, direction: 1 | -1) {
  return (first: SpoolRow, second: SpoolRow): number => {
    const a = amountOf(first);
    const b = amountOf(second);

    if (a === null || b === null) {
      return Number(a === null) - Number(b === null) || compareNames(first, second);
    }

    return (Number(a) - Number(b)) * direction || compareNames(first, second);
  };
}

function inOrder(
  rows: SpoolRow[],
  sort: Sort,
  newestFirst: readonly LoadedList[],
): SpoolRow[] | null {
  switch (sort) {
    case 'name':
      return [...rows].sort(compareNames);
    case 'free':
      return [...rows].sort(byAmount((row) => row.amount.free_g, -1));
    case 'least':
      return [...rows].sort(byAmount((row) => row.amount.net_g, 1));
    default:
      return asLoaded(rows, sort, newestFirst);
  }
}

/** The order of an answer that the server gave in this order and that holds all these rows. */
function asLoaded(
  rows: SpoolRow[],
  sort: Sort,
  newestFirst: readonly LoadedList[],
): SpoolRow[] | null {
  for (const { question, list } of newestFirst) {
    if (viewFromQuery(question).sort !== sort) {
      continue;
    }

    const places = new Map(list.items.map((row, place) => [row.spool.id, place]));

    if (rows.every((row) => places.has(row.spool.id))) {
      return [...rows].sort((a, b) => places.get(a.spool.id)! - places.get(b.spool.id)!);
    }
  }

  return null;
}
