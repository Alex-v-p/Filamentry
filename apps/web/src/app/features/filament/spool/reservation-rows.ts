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
      now: nowText(page, hold),
    }));
}

function nowText(page: SpoolPageData, hold: Hold): string {
  const others = hold.other_spools.map((spool) => spool.label).join(' and ');

  if (hold.held_as === 'linked_estimate' && hold.planned_run_id === null) {
    return 'Not in your plan';
  }

  if (!others) {
    return '';
  }

  // The plate's own reservation on the planned spool, while another one prints it.
  if (hold.phase === 'on_another_spool') {
    const hasEnded = !page.holds.some((one) => one.phase === 'running');

    return hasEnded
      ? `Printed from ${others}, confirm it`
      : `Printing from ${others}, released when you confirm`;
  }

  if (hold.phase === 'running') {
    return `Printing now, planned on ${others}`;
  }

  return hold.phase === 'ended' ? `Printed, planned on ${others}, confirm it` : '';
}
