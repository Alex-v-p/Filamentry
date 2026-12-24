/**
 * Sorting and searching the rows that are already here, for while the server can't be reached (D0,
 * "Offline"). No grams are worked out: rows keep the server's figures, and what only the server can
 * tell (which spools are planned, when one was added) comes from an answer it gave in that order.
 */
import type { FilamentList, FilamentView, ShownList } from './filament-types';
import type { SpoolRow } from './held-rows';
import { ListView, Sort, viewFromQuery } from './list-address';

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

export function hasAllRows(list: FilamentList): boolean {
  return list.items.length === list.total;
}

/**
 * The answer for `wanted` out of the lists loaded before, newest last; null when the rows or their
 * order aren't all here.
 */
export function localList(wanted: ListView, loaded: readonly LoadedList[]): LocalList | null {
  const newestFirst = [...loaded].reverse();
  const base = newestFirst.find(({ question }) => holdsRowsFor(viewFromQuery(question), wanted));

  if (!base) {
    return null;
  }

  const rows = base.list.items.filter((row) => isFound(row, wanted.q));
  const items = inOrder(rows, wanted.sort, newestFirst);

  if (!items) {
    return null;
  }

  const usedUp = base.list.used_up.filter((row) => isFound(row, wanted.q));
  const samples = items.filter((row) => row.spool.is_demo).length;
  const held = viewFromQuery(base.question);
  const isSearched = held.q !== wanted.q;

  // Which used up spools the search leaves is only known with their rows.
  const hasUsedUpRows = held.usedup || base.list.used_up_count === 0;
  let usedUpCount: number | null = base.list.used_up_count;

  if (isSearched) {
    usedUpCount = hasUsedUpRows ? usedUp.length : null;
  }

  const list: ShownList = {
    ...base.list,
    items,
    total: items.length,
    matching: base.list.counts_own_only ? items.length - samples : items.length,
    matching_samples: samples,
    // Only the server adds up grams.
    free_total: isSearched ? null : base.list.free_total,
    used_up: usedUp,
    used_up_count: usedUpCount,
  };

  return { list, receivedAt: base.receivedAt };
}

/** The same filters, and no search or the same one. */
function holdsRowsFor(held: ListView, wanted: ListView): boolean {
  const filtersOf = ({ material, colour, free, needs, loaded }: ListView) =>
    JSON.stringify({ material, colour, free, needs, loaded });

  return (
    filtersOf(held) === filtersOf(wanted) &&
    (held.q === '' || held.q === wanted.q) &&
    (held.usedup || !wanted.usedup)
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
