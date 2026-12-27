/**
 * What the parts of a calculated plan are drawn from. The server has no calculated plan yet: these
 * shapes are provisional, and give way to the generated types. Unknown is null, never 0.
 */
import type { RowStatus } from '../text/row-status';

export interface PlanRow {
  runId: string;
  plateNumber: string | null;
  plateName: string | null;
  spoolName: string | null;
  slot: number | null;
  /** Of the first colour. Null: nothing is reserved. Never the needed grams. */
  reserveG: string | null;
  printSeconds: number | null;
  startAt: string | null;
  endsAt: string | null;
  status: RowStatus;
}

export interface TimelineBar {
  runId: string;
  label: string;
  colourHex: string | null;
  startAt: string;
  endsAt: string | null;
  waitsForFit: boolean;
  isFinished: boolean;
  /** Shown in the bar when the name doesn't fit. */
  number?: string | null;
  colourName?: string | null;
  isFailed?: boolean;
  startIsTentative?: boolean;
  endIsTentative?: boolean;
}

/** A stretch in which you can swap plates. */
export interface SwapHours {
  startAt: string;
  endAt: string;
}

export interface Visit {
  at: string | null;
  steps: string[];
  /** The time may still move. */
  tentative?: boolean;
  /** "Load Black C B-06 in slot 3". */
  loads?: string[];
  fitCheck?: boolean;
}
