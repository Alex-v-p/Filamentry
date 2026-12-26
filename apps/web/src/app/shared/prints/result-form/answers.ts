/**
 * What the owner answered on the form, and nothing else: a field that is left out shows what the
 * server filled in. So a value of the app is never a change, and a fresh look of the server (after
 * a weighing, say) fills only the fields that nobody touched.
 */
import type { DayAndTime } from '../../ui/forms';
import type { FitResult, OwnerResult, SpoolRef } from './api-types';

/** "Still printing" only stands in the log. */
export type Choice = OwnerResult | 'running';

/** "Was the print done when you weighed it?" (D6, "Weighed during the print"). */
export type WeighedAnswer = 'yes' | 'no' | 'unknown';

export interface PartAnswer {
  /** Null: not answered. */
  good?: number | null;

  fit?: FitResult;
}

export interface AmountAnswer {
  /** As typed. */
  grams?: string;

  isUnknown: boolean;

  /**
   * What the amount is about: null for the whole print, or the moment of the weighing when it is
   * only what came off after that. It never counts for the other one.
   */
  after: string | null;

  /** The weighing that was asked about when the grams were typed; none when left out. */
  asked?: string | null;

  /** The line's time in its slot when they were typed: a swap changes it. None without a swap. */
  stay?: string | null;

  /** What "Don't know yet" is about, when it was pressed over grams that don't fit any more. */
  unknownAfter?: string | null;
}

export interface LineAnswer {
  amount?: AmountAnswer;

  /** Null is "Unknown spool". */
  spool?: SpoolRef | null;

  /** It says nothing about another weighing than the one of `weighedAt`. */
  weighed?: { answer: WeighedAnswer; weighedAt: string };
}

export interface AddedLine {
  id: string;

  spool: SpoolRef | null;

  grams: string;

  isUnknown: boolean;
}

export type PhotoAnswer =
  { kind: 'upload'; uploadId: string; name: string; sizeBytes: number } | { kind: 'camera' };

/** Started or Ended, as it stands in its two fields. */
export interface MomentAnswer extends DayAndTime {
  /** Something is typed that is no day or time; the field says so itself. */
  isUnreadable?: boolean;
}

/** "What did you print?" in the log. */
export interface PrintedThing {
  name: string;

  /** Shown under the name, such as "Plate 03, First rail pair". */
  detail: string;

  plateId?: string;

  revisionId?: string;
}

export interface Answers {
  result?: Choice | null;

  /** By revision. */
  parts: Record<string, PartAnswer>;

  /** By the key of the line, see `lineKeys`. */
  lines: Record<string, LineAnswer>;

  added: AddedLine[];

  note?: string;

  photo?: PhotoAnswer;

  printed?: PrintedThing;

  started?: MomentAnswer;

  ended?: MomentAnswer;
}

export const NO_ANSWERS: Answers = { parts: {}, lines: {}, added: [] };
