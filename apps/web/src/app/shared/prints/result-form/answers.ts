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

export interface LineAnswer {
  /** As typed. */
  grams?: string;

  isUnknown?: boolean;

  /** Null is "Unknown spool". */
  spool?: SpoolRef | null;

  weighed?: WeighedAnswer;
}

export interface AddedLine {
  id: string;

  spool: SpoolRef | null;

  grams: string;

  isUnknown: boolean;
}

export type PhotoAnswer =
  { kind: 'upload'; uploadId: string; name: string; sizeBytes: number } | { kind: 'camera' };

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

  /** By the key of the line, see `lineKey`. */
  lines: Record<string, LineAnswer>;

  added: AddedLine[];

  note?: string;

  photo?: PhotoAnswer;

  printed?: PrintedThing;

  started?: DayAndTime;

  ended?: DayAndTime;

  /** "They're two prints" was answered, so the question doesn't stand in the way of a save. */
  isAnotherPrint?: boolean;
}

export const NO_ANSWERS: Answers = { parts: {}, lines: {}, added: [] };
