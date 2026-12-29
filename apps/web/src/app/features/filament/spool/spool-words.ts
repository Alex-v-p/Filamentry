import { toThousandths } from '../../../core/format/decimal';
/** The words around the figures of one spool (H1, H2, H3, H36). */
import type { components } from '../../../core/api/generated/api';
import { runningPrint, SpoolPageData } from '../forms/plan-words';
import { beforePrintText, lastWeighedText } from '../text/state-text';
import { hasUncountedRow } from './reservation-rows';
import { isPositive } from '../text/compare-grams';

type SpoolView = components['schemas']['SpoolView'];

export interface SpoolData {
  page: SpoolPageData;

  spool: SpoolView;
}

/** "B-04, PETG, black. In slot 1, printing now." */
export function spoolSentence(page: SpoolPageData): string {
  const { code, material, colour_name: colour } = page.spool;
  const about = [code, material, colour?.toLowerCase()].filter(Boolean).join(', ');

  if (page.retired_at) {
    return `${about}.`;
  }

  if (!page.slot) {
    return `${about}. Not in a slot.`;
  }

  // The spool holder has no sentence in the design.
  if (page.slot.slot_kind !== 'feeder') {
    return `${about}.`;
  }

  const printing = runningPrint(page) ? ', printing now' : '';

  return `${about}. In slot ${page.slot.channel}${printing}.`;
}

/** It was last weighed before the print that is running now started. */
export function isBeforeRunningPrint(page: SpoolPageData): boolean {
  return !!runningPrint(page) && !!page.last_weighing && !page.last_weighing.during_print;
}

/** "Measured 2 days ago, before the print running now", "Never weighed". */
export function onSpoolCaption(page: SpoolPageData, nowMs: number, fullDates = false): string {
  const { word, detail } = lastWeighedText(
    {
      certainty: page.amount.certainty,
      lastWeighing: page.last_weighing,
      isBeforeRunningPrint: false,
    },
    { nowMs, fullDates },
  );

  if (!page.last_weighing) {
    return detail;
  }

  const isAge = !/^(Weighed|Entered)/.test(detail);
  const lowered = detail.charAt(0).toLowerCase() + detail.slice(1);
  const caption = isAge ? `${word} ${detail}` : `${word}, ${lowered}`;

  if (!isBeforeRunningPrint(page)) {
    return caption;
  }

  return `${caption}, ${beforePrintText('slot').toLowerCase()}`;
}

/** How many plates reserve filament here. */
export function reservedPlates(page: SpoolPageData): number {
  const plates = page.holds
    .filter((hold) => hold.counts && hold.planned_run_id !== null)
    .map((hold) => hold.planned_run_id);

  return new Set(plates).size;
}

export function reservedCaption(page: SpoolPageData): string {
  if (!isPositive(page.amount.reserved_g)) {
    // A listed row that a weighing already saw: the table below explains it.
    return hasUncountedRow(page) ? '' : 'No plan uses it';
  }

  const plates = reservedPlates(page);

  if (plates === 0) {
    return '';
  }

  return plates === 1 ? 'For 1 plate' : `For ${plates} plates`;
}

export function freeCaption(page: SpoolPageData): string {
  if (page.amount.certainty === 'unknown') {
    return 'Not used in plans';
  }

  switch (page.why_not_free) {
    case 'print_running':
      return 'Not for new plates yet. Weigh it after the print, or confirm the print.';
    case 'print_not_confirmed':
      return 'Not for new plates yet. Weigh it, or confirm the print.';
    case null:
      // With a listed row that a weighing already saw, the table below says what is promised.
      return isPositive(page.amount.reserved_g) || hasUncountedRow(page)
        ? ''
        : 'Not promised to anything';
    default:
      return '';
  }
}

export function expectedCaption(page: SpoolPageData): string {
  if (page.amount.expected_left_g === null || page.amount.certainty === 'probably_empty') {
    return '';
  }

  if (!isPositive(page.amount.reserved_g)) {
    return hasUncountedRow(page) ? '' : 'No plan uses it now';
  }

  const running = runningPrint(page) ? ', less what the print running now uses' : '';

  return `Estimated, after the plan${running}`;
}

/** A shortage or a print hold is different even when the stored grams are equal. */
export function hasDifferentFreeAmount(page: SpoolPageData): boolean {
  const { free_g, net_g, short_g, free_unknown_until } = page.amount;

  return (
    toThousandths(free_g) !== toThousandths(net_g) ||
    isPositive(short_g) ||
    free_unknown_until !== null ||
    page.why_not_free === 'print_running' ||
    page.why_not_free === 'print_not_confirmed'
  );
}
