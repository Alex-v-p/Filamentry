/**
 * What the owner answered on the form, and nothing else: a field that is left out shows what the
 * server filled in. So a value of the app is never a change, and a fresh look of the server (after
 * a weighing, say) fills only the fields that nobody touched.
 */
import type { DayAndTime } from '../../ui/forms';
import type { FitResult, OwnerResult, SpoolRef, WeighingQuestion } from './api-types';

/** "Still printing" only stands in the log. */
export type Choice = OwnerResult | 'running';

/** "Was the print done when you weighed it?" (D6, "Weighed during the print"). */
export type WeighedAnswer = 'yes' | 'no' | 'unknown';

export interface PartAnswer {
  typed?: string;
  /** Null: not answered. */
  good?: number | null;

  fit?: FitResult;
}

export interface AmountAnswer {
  whole?: string | null;
  /** As typed. */
  grams?: string;

  isUnknown: boolean;

  /**
   * What the amount is about: null for the whole print, or the ID of the weighing when it is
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
  /** The other field's answer while switching between total and after a weighing. */
  otherAmount?: AmountAnswer;
  channel?: number | null;
  lineId?: string;

  amount?: AmountAnswer;

  /** Null is "Unknown spool". */
  spool?: SpoolRef | null;

  /** `weighedAt` identifies one weighing, including when two readings share a time. */
  weighed?: { answer: WeighedAnswer; weighedAt: string };

  /** Where it was given, to find the line again when the server gives other lines. */
  of?: {
    /** The name of the spool, or "Unknown spool". */
    label: string;

    /** The keys of all lines of the form then. */
    lines: string[];
  };
}

/** An answer with typed grams whose line is gone, under the key of that line. */
export interface KeptAnswer {
  key: string;

  answer: LineAnswer;
}

export interface AddedLine extends LineAnswer {
  id: string;

  spool: SpoolRef | null;
}

/** Typed grams that aren't in their field, but stay readable. */
export interface LeftOut {
  grams: string;

  /**
   * Null: they were for the whole print. Else what came after the weighing of that moment, or after
   * an 'earlier' one of which only saved grams are left.
   */
  after: string | null;

  /** The spool they were typed for, when it has no line now. */
  spool?: string;
}

/** What the server said about weighings of spools or times that the form's own facts don't cover. */
export interface FoundWeighings {
  /** The facts and times it was asked for, see `weighingsKey`: it says nothing about others. */
  about: string;

  /** By spool. */
  questions: Record<string, WeighingQuestion>;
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
  modelId?: string;

  name: string;

  /** Shown under the name, such as "Plate 03, First rail pair". */
  detail: string;

  plateId?: string;

  /** The print of this plate that the accepted plan still wants. */
  plannedRunId?: string;

  revisionId?: string;
}

export interface Answers {
  result?: Choice | null;

  /** By revision. */
  parts: Record<string, PartAnswer>;

  /** By the key of the line, see `lineKeys`. */
  lines: Record<string, LineAnswer>;

  added: AddedLine[];

  /** The one place for typed grams without a line, see `carriedOver`. */
  kept?: KeptAnswer[];

  /** Not an answer of the owner, but kept with them: what is sent again has to be the same. */
  weighings?: FoundWeighings;

  note?: string;

  photo?: PhotoAnswer;

  printed?: PrintedThing;

  started?: MomentAnswer;

  ended?: MomentAnswer;
}

export const NO_ANSWERS: Answers = { parts: {}, lines: {}, added: [] };
