/**
 * The table of states and headlines of the Printer page (D6, "What the Printer page shows per
 * state"): facts in, words out. Slice S4 fills it; S5 uses it on One print.
 */

export type HeadlineState =
  | 'app_not_reached'
  | 'no_printer'
  | 'monitoring_paused'
  | 'connecting'
  | 'no_free_connection'
  | 'status_lost'
  | 'unknown_code'
  | 'preparing'
  | 'printing'
  | 'paused'
  | 'failed'
  | 'cancelled'
  | 'finished'
  | 'ended_unknown'
  | 'idle';

export interface HeadlineFacts {
  state: HeadlineState;

  /** Null when the printer doesn't say. */
  progressPct: number | null;

  /** The printer's own finish time. */
  finishAt: string | null;

  /** When it ended, or the first report after it when nobody saw the end. */
  endedAt: string | null;

  isEndSeen: boolean;

  /** Monitoring is paused until then; null while it is paused until turned on. */
  pausedUntil: string | null;
}

/** Null until slice S4 writes the table. */
export function printHeadline(facts: HeadlineFacts): string | null {
  void facts;

  return null;
}
