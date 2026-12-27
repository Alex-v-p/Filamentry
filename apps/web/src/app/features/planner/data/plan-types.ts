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
}

/** A stretch in which you can swap plates. */
export interface SwapHours {
  startAt: string;
  endAt: string;
}

export interface Visit {
  at: string | null;
  steps: string[];
}
