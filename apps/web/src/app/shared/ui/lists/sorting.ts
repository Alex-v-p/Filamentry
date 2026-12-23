/** Sorting as docs/design/D0.md, "Lists": unknown always last, equal values by name. */
import { FilterCodec } from '../../../core/data/url-filters';

export type SortDirection = 'asc' | 'desc';

export interface SortState {
  key: string;
  direction: SortDirection;
}

/** What a column holds; it decides the first click and how the order is read out. */
export type SortKind = 'name' | 'date' | 'amount' | 'duration';

export type SortValue = string | number | bigint | null;

const ORDER_WORDS: Record<SortKind, Record<SortDirection, string>> = {
  name: { asc: 'A to Z', desc: 'Z to A' },
  date: { asc: 'oldest first', desc: 'newest first' },
  amount: { asc: 'smallest first', desc: 'largest first' },
  duration: { asc: 'shortest first', desc: 'longest first' },
};

const COLLATOR = new Intl.Collator('en-GB', { sensitivity: 'base', numeric: true });

/** Names start A to Z; dates newest first; amounts largest first. Again turns it round. */
export function nextSort(current: SortState | null, key: string, kind: SortKind): SortState {
  if (current?.key === key) {
    return { key, direction: current.direction === 'asc' ? 'desc' : 'asc' };
  }

  return { key, direction: kind === 'name' ? 'asc' : 'desc' };
}

/** `"Sorted by print time, longest first"` */
export function sortAnnouncement(title: string, kind: SortKind, direction: SortDirection): string {
  return `Sorted by ${title.toLowerCase()}, ${ORDER_WORDS[kind][direction]}`;
}

function compareKnown(first: NonNullable<SortValue>, second: NonNullable<SortValue>): number {
  if (typeof first === 'string' && typeof second === 'string') {
    return COLLATOR.compare(first, second);
  }

  if (first === second) {
    return 0;
  }

  return first < second ? -1 : 1;
}

/** For lists that are loaded in full. Gives amounts as `bigint` thousandths or numbers. */
export function sortRows<Row>(
  rows: readonly Row[],
  value: (row: Row) => SortValue,
  name: (row: Row) => string,
  direction: SortDirection,
): Row[] {
  const sign = direction === 'asc' ? 1 : -1;

  return [...rows].sort((first, second) => {
    const a = value(first);
    const b = value(second);
    let order = 0;

    if (a === null || b === null) {
      // Not turned round with the direction: unknown stays at the end.
      order = Number(a === null) - Number(b === null);
    } else {
      order = sign * compareKnown(a, b);
    }

    return order || COLLATOR.compare(name(first), name(second));
  });
}

/**
 * The sort in the address, as `print-time` or `-print-time`. Without one the sort this browser
 * remembers counts, else the default. The default is left out, unless the browser remembers another:
 * then it is written, so that Back and reload give it again. A sort step also writes the order into
 * the entry it leaves, so the caller may remember the new one at the click.
 */
export function sortFilter(
  keys: readonly string[],
  fallback: SortState,
  remembered: () => SortState | null = () => null,
): FilterCodec<SortState> {
  const isFallback = (sort: SortState) =>
    sort.key === fallback.key && sort.direction === fallback.direction;

  const textOf = (sort: SortState) => (sort.direction === 'desc' ? `-${sort.key}` : sort.key);

  return {
    fallback,
    isOrder: true,
    writeInFull: (sort) => [textOf(sort)],
    read: ([text = '']) => {
      const direction = text.startsWith('-') ? 'desc' : 'asc';
      const key = direction === 'desc' ? text.slice(1) : text;

      return keys.includes(key) ? { key, direction } : (remembered() ?? fallback);
    },
    write: (sort) => {
      const saved = remembered();

      if (isFallback(sort) && (saved === null || isFallback(saved))) {
        return [];
      }

      return [textOf(sort)];
    },
  };
}
