/**
 * The print history of a model (D2, "Print history and cost"), from the confirmed prints that the
 * library keeps per revision.
 */
import { localDay } from '../../../core/format/instant';
import type { HistoryPrint, ModelDetail } from '../data/model-types';

export type ResultFilter = 'all' | 'good' | 'failed' | 'cancelled';

export interface HistoryRow {
  print: HistoryPrint;

  /** `null`: the revision that was printed isn't known. */
  revisionLabel: string | null;
}

export interface HistoryFilters {
  result: ResultFilter;

  /** A revision label, `older`, `unknown`, or `null` for all. */
  revision: string | null;

  filament: string | null;

  year: string | null;
}

export interface HistoryTotals {
  confirmed: number;

  good: number;

  failed: number;

  cancelled: number;
}

export const NEWEST_ON_MODEL_PAGE = 5;

export const FIRST_ON_HISTORY_PAGE = 8;

export const MORE_PER_STEP = 24;

const REVISIONS_LISTED = 4;

export function historyRows(detail: ModelDetail): HistoryRow[] {
  const rows: HistoryRow[] = detail.parts.flatMap((part) =>
    part.revisions.flatMap((revision) =>
      revision.prints.map((print) => ({ print, revisionLabel: revision.label })),
    ),
  );

  rows.push(
    ...detail.prints_with_unknown_contents.map((print) => ({ print, revisionLabel: null })),
  );

  return rows.sort(latestFirst);
}

/** An unconfirmed print stands on top; then the latest end; unknown dates last. */
function latestFirst(first: HistoryRow, second: HistoryRow): number {
  const rank = (row: HistoryRow) => (row.print.outcome === 'unknown' ? 0 : 1);

  return (
    rank(first) - rank(second) ||
    (second.print.finished_at ?? '').localeCompare(first.print.finished_at ?? '')
  );
}

/** A partly good print is a good one. */
export function resultOf(print: HistoryPrint): Exclude<ResultFilter, 'all'> | 'unknown' {
  switch (print.outcome) {
    case 'success':
      return 'good';
    case 'failed':
      return print.copies_good ? 'good' : 'failed';
    default:
      return print.outcome;
  }
}

export function resultWords(print: HistoryPrint): string {
  const good = print.copies_good;
  const failed = print.copies_failed;

  if (good && failed) {
    return `Partly good, ${good} of ${good + failed}`;
  }

  const words = {
    good: 'Good',
    failed: 'Failed',
    cancelled: 'Cancelled',
    unknown: 'Result unknown',
  };

  return words[resultOf(print)];
}

export function filamentOf(print: HistoryPrint): string | null {
  return [print.material, print.colour_name].filter(Boolean).join(' ') || null;
}

export function yearOf(print: HistoryPrint): string | null {
  return localDay(print.finished_at)?.slice(0, 4) ?? null;
}

/** Only confirmed prints count. */
export function totals(rows: readonly HistoryRow[]): HistoryTotals {
  const results = rows.map((row) => resultOf(row.print));
  const count = (wanted: string) => results.filter((result) => result === wanted).length;
  const good = count('good');
  const failed = count('failed');
  const cancelled = count('cancelled');

  return { confirmed: good + failed + cancelled, good, failed, cancelled };
}

export function totalsText({ confirmed, good, failed, cancelled }: HistoryTotals): string {
  const parts = [`${good} good`, `${failed} failed`];

  if (cancelled) {
    parts.push(`${cancelled} cancelled`);
  }

  return `${confirmed} ${confirmed === 1 ? 'print' : 'prints'}: ${parts.join(', ')}`;
}

/** The four newest revisions one by one, the others together (all of them up to five). */
export function revisionChoices(
  labelsNewestFirst: readonly string[],
  rows: readonly HistoryRow[],
): { value: string; text: string }[] {
  const listsAll = labelsNewestFirst.length <= REVISIONS_LISTED + 1;
  const listed = listsAll ? labelsNewestFirst : labelsNewestFirst.slice(0, REVISIONS_LISTED);
  const choices = listed.map((label) => ({ value: label, text: `Revision ${label}` }));

  if (!listsAll) {
    choices.push({ value: 'older', text: 'Older revisions' });
  }

  if (rows.some((row) => row.revisionLabel === null)) {
    choices.push({ value: 'unknown', text: 'Unknown' });
  }

  return choices;
}

export function filterRows(
  rows: readonly HistoryRow[],
  filters: HistoryFilters,
  labelsNewestFirst: readonly string[],
): HistoryRow[] {
  const newest = labelsNewestFirst.slice(0, REVISIONS_LISTED);
  const matchesRevision = (label: string | null): boolean => {
    switch (filters.revision) {
      case null:
        return true;
      case 'unknown':
        return label === null;
      case 'older':
        return label !== null && !newest.includes(label);
      default:
        return label === filters.revision;
    }
  };

  return rows.filter(
    (row) =>
      // An unconfirmed print is in none of the other filters.
      (filters.result === 'all' || resultOf(row.print) === filters.result) &&
      matchesRevision(row.revisionLabel) &&
      (filters.filament === null || filamentOf(row.print) === filters.filament) &&
      (filters.year === null || yearOf(row.print) === filters.year),
  );
}
