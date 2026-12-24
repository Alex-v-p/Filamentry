/** What a new amount means for the plan and the running print (H18.6, H18.8, H18.15). */
import type { components } from '../../../core/api/generated/api';
import { roundedGrams } from '../text/amount-text';
import { isLess, isPositive } from '../text/compare-grams';

export type SpoolPageData = components['schemas']['SpoolPage'];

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

/**
 * "Your plan needs 174 g and still fits." Null without a plan, when it no longer fits, and while
 * a print that was weighed halfway leaves open what is free. `plan` has the figures that count
 * after the save.
 */
export function stillFitsSentence(
  page: SpoolPageData,
  newNetG: string | null,
  plan: SpoolPageData['amount'] = page.amount,
): string | null {
  const reserved = plan.reserved_g;
  const isOpen = plan.free_unknown_until !== null;

  if (isOpen || !isPositive(reserved) || newNetG === null || isLess(newNetG, reserved)) {
    return null;
  }

  if (plan.reserved_misses_waste) {
    return `${FITS_WITHOUT_WASTE} ${WEIGH_AFTER}`;
  }

  const start = `Your plan needs ${roundedGrams(reserved, 'reserved')} and still fits`;
  const but = butPrinting(page);

  return but ? `${start}, ${but}` : `${start}.`;
}

export interface PlanNote {
  kind: 'ok' | 'info' | 'warn';

  title: string;

  text: string;
}

/** What the server says a new empty weight leaves. */
export type NewEmptyWeight = Pick<
  components['schemas']['TareCorrectionView'],
  'net_g' | 'short_g' | 'free_unknown_until'
>;

/** The note under a new empty weight. */
export function emptyWeightNote(page: SpoolPageData, change: NewEmptyWeight): PlanNote | null {
  const reserved = page.amount.reserved_g;
  const { net_g: newNetG, short_g: shortG } = change;

  if (!isPositive(reserved) || newNetG === null) {
    return null;
  }

  const needed = roundedGrams(reserved, 'reserved');

  if (shortG === null || !isPositive(shortG)) {
    // The print that was weighed halfway leaves open whether the plan fits.
    if (change.free_unknown_until !== null) {
      return null;
    }

    // Never the green note: the plan may need more than its estimates say.
    if (page.amount.reserved_misses_waste) {
      return { kind: 'info', title: FITS_WITHOUT_WASTE, text: WEIGH_AFTER };
    }

    const but = butPrinting(page);

    return {
      kind: 'ok',
      title: 'Your plan still fits',
      text: but ? `It needs ${needed}, ${but}` : `It needs ${needed}.`,
    };
  }

  const left = roundedGrams(newNetG, 'onSpool');
  const short = roundedGrams(shortG, 'short');
  const labels = plates(page);
  const verb = labels.length > 1 ? 'need' : 'needs';
  const together = labels.length > 1 ? ' together' : '';

  return {
    kind: 'warn',
    title: `${left} left, ${short} for your plan`,
    text: labels.length ? `${names(labels)} ${verb} ${needed}${together}.` : '',
  };
}
