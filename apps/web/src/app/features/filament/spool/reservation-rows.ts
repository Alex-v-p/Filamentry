/** The rows of "Reserved for your plan" (H1, H33.20). */
import { exactGrams } from '../forms/preview-grams';
import type { SpoolPageData } from '../forms/plan-words';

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
    return 'Already in the weighing';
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

  // Not said for a plate that prints from another spool ("on_another_spool"): whether that
  // print still runs is only known on the other spool, and missing information is no end.
  return hold.phase === 'ended' ? `Printed, planned on ${others}, confirm it` : '';
}

/** A listed row that the totals leave out. */
export function hasUncountedRow(page: SpoolPageData): boolean {
  return page.holds.some((hold) => hold.grams !== null && !hold.counts);
}
