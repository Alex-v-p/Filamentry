/**
 * The print history of a model (D2, "Print history and cost"), from the confirmed prints that the
 * library keeps per revision.
 */
import { fromThousandths, toThousandths } from '../../../core/format/decimal';
import { localDay } from '../../../core/format/instant';
import { formatGramsAmount } from '../../../shared/ui/numbers';
import type { UsageLineView } from '../../../shared/prints/result-form/api-types';
import type { HistoryPrint, ModelDetail } from '../data/model-types';
import { printsText } from '../data/model-words';

export type ResultFilter = 'all' | 'good' | 'failed' | 'cancelled';

/** One print. The library has a record per revision that was on the plate; here they are one. */
export interface HistoryRow {
  print: HistoryPrint;

  /** Of this model. Empty: the revision that was printed isn't known. */
  revisions: readonly PrintedRevision[];
}

export interface PrintedRevision {
  id: string;

  label: string;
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
  const known: HistoryRow[] = detail.parts.flatMap((part) =>
    part.revisions.flatMap(({ id, label, prints }) =>
      prints.map((print) => ({ print, revisions: [{ id, label }] })),
    ),
  );
  const unknown = detail.prints_with_unknown_contents.map((print) => ({ print, revisions: [] }));

  return onePerPrint(known, unknown)
    .map((row) =>
      row.print.plate_grams == null
        ? row
        : { ...row, print: { ...row.print, grams: row.print.plate_grams } },
    )
    .sort(latestFirst);
}

/** A print that isn't fully known can stand under a revision and under the unknown ones. */
function onePerPrint(known: readonly HistoryRow[], unknown: readonly HistoryRow[]): HistoryRow[] {
  const rows: HistoryRow[] = [];
  const rowOfPrint = new Map<string, number>();

  for (const row of [...known, ...unknown]) {
    const printId = row.print.attempt_id;
    const at = printId === null ? undefined : rowOfPrint.get(printId);

    if (at !== undefined) {
      rows[at] = together(rows[at], row);
      continue;
    }

    if (printId !== null) {
      rowOfPrint.set(printId, rows.length);
    }

    rows.push(row);
  }

  return rows;
}

function together(first: HistoryRow, second: HistoryRow): HistoryRow {
  return {
    revisions: [...first.revisions, ...second.revisions],
    print: {
      ...first.print,
      copies: sumOfKnown(first.print.copies, second.print.copies),
      copies_good: sumOfKnown(first.print.copies_good, second.print.copies_good),
      copies_failed: sumOfKnown(first.print.copies_failed, second.print.copies_failed),
      grams: gramsTogether(first.print.grams, second.print.grams),
      plate_grams: first.print.plate_grams ?? second.print.plate_grams,
    },
  };
}

/** One part unknown makes the whole unknown. */
function sumOfKnown(first: number | null, second: number | null): number | null {
  return first === null || second === null ? null : first + second;
}

function gramsTogether(first: string | null, second: string | null): string | null {
  const [one, other] = [toThousandths(first), toThousandths(second)];

  return one === null || other === null ? null : fromThousandths(one + other, 3);
}

/**
 * "At least 20 g" when only what came off after a weighing is known. The library doesn't keep that
 * part, so it comes from the booked lines of the print.
 */
export function usedText(
  grams: string | null,
  lines: readonly Pick<UsageLineView, 'grams' | 'after_weigh_in_g'>[],
): string {
  if (lines.length === 0) {
    return formatGramsAmount(grams, 'used') ?? 'Unknown';
  }

  const known = lines.reduce(
    (sum, line) => sum + (toThousandths(line.grams ?? line.after_weigh_in_g) ?? 0n),
    0n,
  );
  const total = formatGramsAmount(fromThousandths(known, 3), 'used');

  return lines.every((line) => toThousandths(line.grams) !== null)
    ? (total ?? 'Unknown')
    : known > 0n
      ? `At least ${total}`
      : 'Unknown';
}

/** "Revision b", "Revisions a and b" */
export function revisionText({ revisions }: HistoryRow): string {
  const labels = revisionLabels(revisions);

  if (labels.length === 0) {
    return 'Revision unknown';
  }

  return `${labels.length === 1 ? 'Revision' : 'Revisions'} ${labels.join(' and ')}`;
}

/** Two parts can both have a revision a. */
export function revisionLabels(revisions: readonly PrintedRevision[]): string[] {
  return [...new Set(revisions.map((one) => one.label))].sort();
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

  return `${printsText(confirmed)}: ${parts.join(', ')}`;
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

  if (rows.some((row) => row.revisions.length === 0)) {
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
  const matchesRevision = (row: HistoryRow): boolean => {
    const labels = revisionLabels(row.revisions);

    switch (filters.revision) {
      case null:
        return true;
      case 'unknown':
        return labels.length === 0;
      case 'older':
        return labels.some((label) => !newest.includes(label));
      default:
        return labels.includes(filters.revision);
    }
  };

  return rows.filter(
    (row) =>
      // An unconfirmed print is in none of the other filters.
      (filters.result === 'all' || resultOf(row.print) === filters.result) &&
      matchesRevision(row) &&
      (filters.filament === null || filamentOf(row.print) === filters.filament) &&
      (filters.year === null || yearOf(row.print) === filters.year),
  );
}
