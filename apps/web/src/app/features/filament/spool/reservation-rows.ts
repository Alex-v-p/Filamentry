/** The rows of "Reserved for your plan" (H1, H33.20). */
import { localDay } from '../../../core/format/instant';
import { formatWhen } from '../../../shared/ui/numbers/times';
import { timeText } from '../../planner/text/tentative';
import { whenText } from '../../planner/text/when-text';
import type { SpoolPageData } from '../forms/plan-words';
import { exactGrams } from '../text/amount-text';

export interface ReservationRow {
  plate: string;

  /** The parts on the plate; empty when the plan doesn't name them. */
  parts: string;

  /** When the accepted plan starts it; empty outside the plan and once it has started. */
  starts: string;

  estimate: string;

  reserved: string;

  /** Empty for a plate that hasn't started: the page doesn't know when it will. */
  now: string;
}

type Hold = SpoolPageData['holds'][number];

/**
 * `now` is the clock of the plan, which decides what "Today" is. With `usesFullDates` the starts of
 * the sample plan are dates of the recording, so they are written in full (D9, "Which clock").
 */
export function reservationRows(
  page: SpoolPageData,
  now: string,
  usesFullDates = false,
): ReservationRow[] {
  return page.holds
    .filter((hold) => hold.grams !== null && hold.held_as !== 'unsplit_total')
    .map((hold) => ({
      plate: plateText(hold),
      parts: hold.planned?.part_names.join(', ') ?? '',
      starts: startsText(hold, now, usesFullDates),
      estimate: hold.estimate_g === null ? 'Unknown' : `≈${exactGrams(hold.estimate_g)}`,
      reserved: exactGrams(hold.grams),
      now: nowText(hold),
    }));
}

function plateText({ planned, label }: Hold): string {
  const fromPlan = [planned?.number, planned?.name].filter(Boolean).join(' ');

  return fromPlan || (label ?? 'A print');
}

/** "Today, 19:16", "Fri 07:00", "about 19:16, tentative", "Thu 15 Jan 2026, 19:16", "Unknown". */
function startsText({ planned }: Hold, now: string, usesFullDates: boolean): string {
  // Place 0 is a print outside the plan, which has no planned start.
  if (!planned || planned.place === 0 || planned.has_started) {
    return '';
  }

  if (planned.starts_at === null) {
    return 'Unknown';
  }

  if (planned.is_demo && usesFullDates) {
    const { full } = formatWhen(planned.starts_at, 0, { fullDate: true })!;

    return timeText(full, planned.is_tentative, 'end');
  }

  const when = whenText(planned.starts_at, now);
  const isToday = localDay(planned.starts_at) === localDay(now);

  const text = timeText(when, planned.is_tentative, 'end');

  // "Today" leads, so that a tentative time reads "Today, about 19:16, tentative".
  return isToday ? `Today, ${text}` : text;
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
