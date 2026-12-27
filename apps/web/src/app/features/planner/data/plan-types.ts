/**
 * What the parts of a calculated plan are drawn from. The server has no calculated plan yet: these
 * shapes are provisional, and give way to the generated types. Unknown is null, never 0.
 */
import type { RowStatus } from '../text/row-status';

/** One colour of a print. Reserved and needed grams are two things: see the server's row. */
export interface PlanLine {
  channel: number;
  colourName: string | null;
  spoolName: string | null;
  slot: number | null;
  /** Null: nothing is reserved. */
  reservedG: string | null;
  neededG: string | null;
  /** Printed, and "Don't know yet": what was reserved stays held. */
  gramsUnknown: boolean;
}

// The optional fields are what only rows of the server fill in so far.
export interface PlanRow {
  runId: string;
  plateNumber: string | null;
  plateName: string | null;
  spoolName: string | null;
  slot: number | null;
  /** Of the first colour. Null: nothing is reserved. Never the needed grams. */
  reserveG: string | null;
  /** Of the first colour, or what a left out plate needs. */
  neededG?: string | null;
  /** Every colour. */
  lines?: PlanLine[];
  /** A repeat that holds its old grams until the new slice is in. */
  isPlaceholder?: boolean;
  startIsTentative?: boolean;
  endIsTentative?: boolean;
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
