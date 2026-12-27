/** The words of the lists of prints and of One print (D6, "One print and all prints"). */
import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';
import { formatDate, formatTime, parseInstant } from '../../../core/format/instant';
import type { StatusKind } from '../../../shared/ui/feedback/status';
import type { IconName } from '../../../shared/ui/icon/icons';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';

type Schemas = components['schemas'];

export type PrintRow = Schemas['PrintRow'];

export type AttemptView = Schemas['AttemptView'];

export type EndView = Schemas['EndView'];

export interface ResultWords {
  kind: StatusKind;

  icon: IconName;

  words: string;
}

const WEEKDAY = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Europe/Brussels',
  weekday: 'short',
});

/** `"Thu 15 Jan"`, or "Unknown". */
export function dayText(value: string | null | undefined): string {
  const instant = parseInstant(value);

  // Without the year.
  return instant === null
    ? 'Unknown'
    : `${WEEKDAY.format(instant)} ${formatDate(value)!.slice(0, -5)}`;
}

/** `"Fri 01:02"`; "before" goes with an end that nobody saw. */
export function endedText(end: EndView): string {
  const instant = parseInstant(end.ended_by);

  if (instant === null) {
    return 'Unknown';
  }

  const moment = `${WEEKDAY.format(instant)} ${formatTime(end.ended_by)}`;

  return end.is_seen ? moment : `Before ${moment}`;
}

export function reportedWords(state: AttemptView['state']): ResultWords {
  switch (state) {
    case 'succeeded':
      return { kind: 'ok', icon: 'check', words: 'Finished' };
    case 'failed':
      return { kind: 'bad', icon: 'x', words: 'Failed' };
    case 'cancelled':
      return { kind: 'none', icon: 'x', words: 'Cancelled' };
    case 'running':
      return { kind: 'none', icon: 'printer', words: 'Printing' };
    default:
      return { kind: 'none', icon: 'q', words: 'Result unknown' };
  }
}

export interface ResultFacts {
  result: AttemptView['owner_result'];

  good: number | null;

  copies: number | null;

  doesNotFit: boolean;
}

/** The owner's result in words. Null: there is none yet. */
export function resultWords({ result, good, copies, doesNotFit }: ResultFacts): ResultWords | null {
  const fit = doesNotFit ? ', doesn’t fit' : '';
  const hasParts = good !== null && copies !== null && copies > 1;
  const parts = hasParts ? `, ${good} of ${copies}` : '';

  switch (result) {
    case 'good':
      return { kind: 'ok', icon: 'check', words: `Good${parts}${fit}` };
    case 'partly_good':
      return { kind: 'warn', icon: 'warn', words: `Partly good${parts}${fit}` };
    case 'failed':
      return { kind: 'bad', icon: 'x', words: 'Failed' };
    case 'cancelled':
      return { kind: 'none', icon: 'x', words: 'Cancelled' };
    case 'unknown':
      return { kind: 'none', icon: 'q', words: 'Result unknown' };
    default:
      return null;
  }
}

/** What a row of All prints says under "Result". */
export function rowResult(row: PrintRow): ResultWords {
  const owners = resultWords({
    result: row.result,
    good: row.good,
    copies: row.copies,
    doesNotFit: row.does_not_fit,
  });

  return owners ?? { kind: 'warn', icon: 'q', words: 'Needs you' };
}

export function rowSource(row: PrintRow): string {
  const source = row.is_imported ? 'Imported' : row.is_by_hand ? 'Entered by you' : 'Observed';
  const notes = [source];

  if (row.needs_you && row.result !== null) {
    notes.push('Needs you');
  }

  if (row.is_possibly_the_same) {
    notes.push('Possibly the same');
  }

  return notes.join('. ');
}

/** Grams of a print without a result are never shown as sure. */
export function rowUsed(row: PrintRow): string {
  const grams = formatGramsAmount(row.used_g, 'used');

  if (grams === null || (row.needs_you && row.result === null)) {
    return 'Unknown';
  }

  return row.used_is_minimum ? `At least ${grams}` : grams;
}

export function durationText(seconds: number | null, isMinimum: boolean): string {
  const length = formatDuration(seconds);

  if (length === null) {
    return 'Unknown';
  }

  return isMinimum ? `At least ${length}` : length;
}

/** The good and all pieces of a print's parts, for the words of its result. */
export function goodParts(contents: AttemptView['contents']): {
  good: number | null;
  copies: number | null;
} {
  if (!contents.length) {
    return { good: null, copies: null };
  }

  const isUnknown = contents.some((one) => one.good === null);
  const good = isUnknown ? null : contents.reduce((sum, one) => sum + one.good!, 0);
  const copies = contents.reduce((sum, one) => sum + one.copies, 0);

  return { good, copies };
}

export function attemptName(print: AttemptView): string {
  const linked = print.contents.find((content) => content.model_name !== null)?.model_name;

  return linked ?? print.label ?? 'Unnamed print';
}
