/** What a new amount means for the plan and the running print (H18.6, H18.8, H18.15). */
import type { components } from '../../../core/api/generated/api';
import { onSpoolText, roundedGrams } from '../text/amount-text';
import { isLess, isPositive } from '../text/compare-grams';
import { freeText } from '../text/free-text';

export type SpoolPageData = components['schemas']['SpoolPage'];

type Amount = SpoolPageData['amount'];

/** The plates that reserve filament on this spool and still count. */
function plates(page: SpoolPageData): string[] {
  return page.holds
    .filter((hold) => hold.held_as === 'reservation' && hold.counts)
    .map((hold) => hold.label ?? 'A plate');
}

/** The print that is using the spool now, when one surely is. */
export function runningPrint(page: SpoolPageData): string | null {
  const running = page.holds.find((hold) => hold.phase === 'running' && hold.is_certain);

  return running ? (running.label ?? 'A print') : null;
}

function names(labels: readonly string[]): string {
  const last = labels.at(-1);

  return labels.length > 1 ? `${labels.slice(0, -1).join(', ')} and ${last}` : (last ?? '');
}

const FITS_WITHOUT_WASTE = 'Still fits, without colour-change waste.';

const WEIGH_AFTER = 'Weigh it after the print.';

/**
 * "but Two-tone label is using Black A. Weigh it after the print." Only for a print without an
 * estimate, which holds the whole spool; one with a reservation is already in the figures.
 */
function butPrinting(page: SpoolPageData): string | null {
  const print = page.holds.find(
    (hold) => hold.phase === 'running' && hold.is_certain && hold.held_as === 'whole_spool',
  );

  return print
    ? `but ${print.label ?? 'A print'} is using ${page.spool.label}. ${WEIGH_AFTER}`
    : null;
}

/** Whether the plan fits can't be said: what is on the spool is only a bound, or not known. */
function leavesPlanOpen(amount: Amount): boolean {
  return amount.net_g === null || amount.is_upper_bound || amount.free_unknown_until !== null;
}

/**
 * "Your plan needs 174 g and still fits." Null without a plan, when it no longer fits, and while
 * a print that was weighed halfway leaves open what is free. `plan` has the figures that count
 * after the save.
 */
export function stillFitsSentence(
  page: SpoolPageData,
  newNetG: string | null,
  plan: Amount = page.amount,
): string | null {
  const reserved = plan.reserved_g;

  if (
    leavesPlanOpen(plan) ||
    !isPositive(reserved) ||
    newNetG === null ||
    isLess(newNetG, reserved)
  ) {
    return null;
  }

  if (plan.reserved_misses_waste) {
    return `${FITS_WITHOUT_WASTE} ${WEIGH_AFTER}`;
  }

  const start = `Your plan needs ${roundedGrams(reserved, 'reserved')} and still fits`;
  const but = butPrinting(page);

  return but ? `${start}, ${but}` : `${start}.`;
}

/**
 * "Still fits, Black C needs 162 g" or "12 g short on Black C", for a spool that gets the grams of
 * another one. `after` is its amount then. Null without a plan, and when it can't be said.
 */
export function planAfterMoveText(page: SpoolPageData, after: Amount): string | null {
  const label = page.spool.label;

  if (!isPositive(after.reserved_g)) {
    return null;
  }

  const free = freeText(after);

  if (free.isShort) {
    return `${free.text} on ${label}`;
  }

  if (leavesPlanOpen(after)) {
    return null;
  }

  if (after.reserved_misses_waste) {
    return `${FITS_WITHOUT_WASTE} ${WEIGH_AFTER}`;
  }

  const start = `Still fits, ${label} needs ${roundedGrams(after.reserved_g, 'reserved')}`;
  const but = butPrinting(page);

  return but ? `${start}, ${but}` : start;
}

export interface PlanNote {
  kind: 'ok' | 'info' | 'warn';

  title: string;

  text: string;
}

/** The note under a new empty weight. `after` is what the server says that it leaves. */
export function emptyWeightNote(page: SpoolPageData, after: Amount): PlanNote | null {
  if (!isPositive(after.reserved_g)) {
    return null;
  }

  if (freeText(after).isShort) {
    return shortNote(page, after);
  }

  if (leavesPlanOpen(after)) {
    return null;
  }

  // Never the green note: the plan may need more than its estimates say.
  if (after.reserved_misses_waste) {
    return { kind: 'info', title: FITS_WITHOUT_WASTE, text: WEIGH_AFTER };
  }

  const needed = roundedGrams(after.reserved_g, 'reserved');
  const but = butPrinting(page);

  return {
    kind: 'ok',
    title: 'Your plan still fits',
    text: but ? `It needs ${needed}, ${but}` : `It needs ${needed}.`,
  };
}

/** "138 g left, 12 g short for your plan", "At most 18 g left, at least 9 g short for your plan". */
function shortNote(page: SpoolPageData, after: Amount): PlanNote {
  const isEmpty = after.certainty === 'probably_empty';
  const left = isEmpty ? onSpoolText(after) : `${onSpoolText(after)} left`;
  const short = freeText(after).text.replace('At least', 'at least');

  return {
    kind: 'warn',
    title: `${left}, ${short} for your plan`,
    text: neededText(page, after),
  };
}

/**
 * "Plate 01 and Rear sleeve need 174 g together." Empty for a bound: a print that already took a
 * part of its filament is still in the reserved grams, but not in the shortage.
 */
function neededText(page: SpoolPageData, after: Amount): string {
  const labels = plates(page);

  if (labels.length === 0 || leavesPlanOpen(after)) {
    return '';
  }

  const needed = roundedGrams(after.reserved_g, 'reserved');

  return labels.length > 1
    ? `${names(labels)} need ${needed} together.`
    : `${names(labels)} needs ${needed}.`;
}
