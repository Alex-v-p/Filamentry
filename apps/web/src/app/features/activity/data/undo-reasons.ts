/**
 * Why an entry can’t be undone: the same words in its row and in the window (docs/design/D9.md,
 * "Other reasons" and "When").
 */
import { formatTime, localDay } from '../../../core/format/instant';
import type { LocalDay } from '../../../shared/ui/forms/values/local-time';
import type { Entry, UndoState } from './activity-types';
import { FIELD_NAMES, dayAndMonth } from './entry-words';

/** What stands in the way. The row has it from its entry, the window from the refusal. */
export type InTheWay = Partial<
  Pick<UndoState, 'reason' | 'by_event_id' | 'by_occurred_at' | 'by_measured_at' | 'newer_changes'>
> & {
  /** How many pictures of alerts the undo would delete. Only a refusal has it. */
  pictures?: number;
};

/** One text, in which a time can be a link to the entry of that time. */
export interface ReasonText {
  before: string;

  link: { words: string; eventId: string } | null;

  after: string;
}

const PRINT_IS_OVER =
  'Can’t be undone: it was muted until a print ended, and that print isn’t running any more.';

/** For a reason that this page doesn’t know: a newer server can have more of them. */
export const NO_REASON = 'Can’t be undone.';

/** Null: nothing is said about it, as for a kind that has no undo. */
export function rowReason(entry: Entry, today: LocalDay): ReasonText | null {
  if (entry.undo.availability !== 'impossible' || entry.undo.reason === 'not_offered') {
    return null;
  }

  return knownReason(entry, entry.undo, today) ?? plain(NO_REASON);
}

/** Null for a reason without words here. */
export function knownReason(entry: Entry, found: InTheWay, today: LocalDay): ReasonText | null {
  switch (found.reason) {
    case 'sample_entry':
      return plain('Can’t be undone: this is a sample entry.');
    case 'pictures_deleted':
      return plain('Can’t be undone: the pictures are gone.');
    case 'pictures_would_go':
      return plain(picturesText(found.pictures));
    case 'demo_removed':
      return plain('Can’t be undone: the demo data was removed.');
    case 'newer_weighing':
      return plain(newerWeightText(entry, found, today));
    case 'corrected':
      return correctedText(found, today);
    case 'mute_ended':
      return plain('Can’t be undone: this mute has already ended.');
    case 'mute_end_passed':
      return plain('Can’t be undone: the time it was muted for has passed.');
    case 'print_already_ended':
    case 'print_not_running':
      return plain(PRINT_IS_OVER);
    case 'changed_since':
      return plain(changedText(found, today));
    default:
      return null;
  }
}

/** "Undone at 18:02", or "Undone on 14 January at 18:02". */
export function undoneAtText(instant: string, today: LocalDay): string {
  const time = splitTime(instant, today);

  return time ? `Undone ${atDay(time.day)}${time.clock}` : 'Undone';
}

export function asPlainText({ before, link, after }: ReasonText): string {
  return `${before}${link?.words ?? ''}${after}`;
}

function plain(text: string): ReasonText {
  return { before: text, link: null, after: '' };
}

/** An earlier, shorter time to keep pictures: undoing would delete the ones that are older. */
function picturesText(count: number | undefined): string {
  const pictures = count === 1 ? '1 picture' : count ? `${count} pictures` : 'pictures';

  return `Can’t be undone: it would delete ${pictures} of alerts.`;
}

/** "White has a newer weight from 18:15", or "from 14 January, 18:15". */
function newerWeightText(entry: Entry, found: InTheWay, today: LocalDay): string {
  const name = entry.items.find((item) => item.kind === 'spool')?.name ?? 'the spool';
  const time = splitTime(found.by_measured_at ?? found.by_occurred_at, today);

  if (!time) {
    return `Can’t be undone: ${name} has a newer weight.`;
  }

  const from = time.day ? `${time.day}, ${time.clock}` : time.clock;

  return `Can’t be undone: ${name} has a newer weight from ${from}.`;
}

/** "this was corrected at 18:05", or "on 14 January at 18:05". */
function correctedText(found: InTheWay, today: LocalDay): ReasonText {
  const time = splitTime(found.by_occurred_at, today);
  const after = '. Undo the correction first.';

  if (!time) {
    return plain(`Can’t be undone: this was corrected later${after}`);
  }

  const before = `Can’t be undone: this was corrected ${atDay(time.day)}`;

  return found.by_event_id
    ? { before, link: { words: time.clock, eventId: found.by_event_id }, after }
    : plain(`${before}${time.clock}${after}`);
}

/** "the name was changed again at 17:55" */
function changedText(found: InTheWay, today: LocalDay): string {
  const field = FIELD_NAMES[Object.keys(found.newer_changes ?? {})[0]];
  const what = field ? `the ${field.toLowerCase()} was` : 'it was';
  const time = splitTime(found.by_occurred_at, today);

  return `Can’t be undone: ${what} changed again${time ? ` ${atDay(time.day)}${time.clock}` : ''}.`;
}

function atDay(day: string | null): string {
  return day ? `on ${day} at ` : 'at ';
}

/** The day is null for today. Null when the time isn’t known. */
function splitTime(
  instant: string | null | undefined,
  today: LocalDay,
): { day: string | null; clock: string } | null {
  const clock = formatTime(instant);
  const day = localDay(instant);

  if (!clock || !day) {
    return null;
  }

  return { day: day === today ? null : dayAndMonth(day, today), clock };
}
