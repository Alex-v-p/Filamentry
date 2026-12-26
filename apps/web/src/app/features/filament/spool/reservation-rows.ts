/** The rows of "Reserved for your plan" (H1, H33.20). */
import type { SpoolPageData } from '../forms/plan-words';
import { exactGrams } from '../text/amount-text';

export interface ReservationRow {
  plate: string;

  estimate: string;

  reserved: string;

  /** Empty for a plate that hasn't started: the page doesn't know when it will. */
  now: string;
}

type Hold = SpoolPageData['holds'][number];

export function reservationRows(page: SpoolPageData): ReservationRow[] {
  return page.holds
    .filter((hold) => hold.grams !== null && hold.held_as !== 'unsplit_total')
    .map((hold) => ({
      plate: hold.label ?? 'A print',
      estimate: hold.estimate_g === null ? 'Unknown' : exactGrams(hold.estimate_g),
      reserved: exactGrams(hold.grams),
      now: nowText(hold),
    }));
}

function nowText(hold: Hold): string {
  // A later weighing already saw what the print took, so the row no longer lowers anything.
  if (!hold.counts) {
    const hasFailed = hold.phase === 'ended' && hold.result === 'failed';

    return hasFailed ? 'Failed, not confirmed. Already in the weighing' : 'Already in the weighing';
  }

  const others = hold.other_spools.map((spool) => spool.label).join(' and ');

  if (hold.held_as === 'linked_estimate' && hold.planned_run_id === null) {
    return 'Not in your plan';
  }

  if (!others) {
    return '';
  }

  if (hold.phase === 'running') {
    return `Printing now, planned on ${others}`;
  }

  if (hold.phase === 'on_another_spool') {
    return elsewhereText(hold, others);
  }

  return hold.phase === 'ended' ? `Printed, planned on ${others}, confirm it` : '';
}

/** On the spool that a plate was planned on, while it prints from another one. */
function elsewhereText(hold: Hold, others: string): string {
  switch (hold.other_phase) {
    case 'running':
      return `Printing from ${others}, released when you confirm`;
    case 'ended':
      return `Printed from ${others}, confirm it`;
    default:
      // Missing information is no end.
      return '';
  }
}

/** A listed row that the totals leave out. */
export function hasUncountedRow(page: SpoolPageData): boolean {
  return page.holds.some((hold) => hold.grams !== null && !hold.counts);
}
