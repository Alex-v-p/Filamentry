/** The other words of the planner page that the server leaves to the page. */
import { formatDateTime, formatTime, localDay } from '../../../core/format/instant';
import { formatDuration } from '../../../core/format/duration';
import type { HoursSettings, PageView, PlanSpool } from '../data/page-types';
import { spoolInUseText } from './spool-in-use';
import { timeText } from './tentative';
import { longWhen } from './when-text';

type Totals = NonNullable<PageView['totals']>;

/** `"Plan accepted today at 18:10"` */
export function acceptedText(acceptedAt: string | null | undefined, now: string): string {
  if (!acceptedAt) {
    return 'Plan accepted';
  }

  return localDay(acceptedAt) === localDay(now)
    ? `Plan accepted today at ${formatTime(acceptedAt)}`
    : `Plan accepted ${formatDateTime(acceptedAt, Date.parse(now))}`;
}

/** "Ends" and "off the bed" are two things, and are never merged into one time. */
export function endText(
  totals: Totals,
  now: string,
  isTentative: boolean,
  awaitsSlice = false,
): string {
  const ends = totals.last_print_ends_at;
  const plates =
    totals.plates_total > 0 ? ` ${totals.plates_planned} of ${totals.plates_total} plates.` : '';

  if (ends === null) {
    return `The end of the last print is unknown.${plates}`;
  }

  const until = isTentative && awaitsSlice ? ' until the new slice is in' : '';
  const when = `${timeText(longWhen(ends, now), isTentative, 'end')}${until}`;
  // A tentative end stands between commas before "and".
  const comma = isTentative ? ',' : '';
  const offBed =
    totals.off_bed_at === null
      ? ''
      : `${comma} and can come off the bed from ${timeText(
          longWhen(totals.off_bed_at, now),
          isTentative,
          'sentence',
        )}`;

  return `The last print ends ${when}${offBed}.${plates}`;
}

export interface SplitPart {
  value: string;

  words: string;
}

/** Printing, swaps and waiting stand apart. */
export function splitParts(totals: Totals): SplitPart[] {
  const length = (seconds: number | null) => formatDuration(seconds) ?? 'Unknown';

  return [
    { value: length(totals.print_s), words: 'printing' },
    { value: length(totals.swap_s), words: 'swaps, cooling included' },
    { value: length(totals.waiting_s), words: 'waiting until you’re home' },
  ];
}

/** `closedAt` is when the plan was finished. The server has no time for the last removal. */
export function finishedText(closedAt: string | null, now: string, leftOut: number): string {
  const end = closedAt === null ? '' : ` The plan was finished ${longWhen(closedAt, now)}.`;
  const left =
    leftOut === 0
      ? ''
      : ` ${leftOut === 1 ? '1 plate is' : `${leftOut} plates are`} still left out.`;

  return `${end}${left}`.trim();
}

export function leftOutTitle(leftOut: number, firstName: string | null): string {
  if (leftOut === 1) {
    return `${firstName ?? 'A plate'} is left out`;
  }

  return `${leftOut} plates are left out`;
}

const WHEN_UNKNOWN: Record<string, string> = {
  print_ends: 'Unknown until the print ends',
  print_confirmed: 'Unknown until you confirm the print',
  weighed: 'Unknown until you weigh it',
};

/** What stays on a spool after the plan, or why nobody can say. */
export function spoolLines(spool: PlanSpool): string[] {
  const lines = [`${Math.round(Number(spool.reserved_g))} g reserved`];

  if (spool.left_after_g !== null) {
    lines.push(`About ${Math.round(Number(spool.left_after_g))} g left after`);
  }

  if (spool.is_in_use_by !== null) {
    lines.push(spoolInUseText('in_use', spool.is_in_use_by));
  } else if (spool.free_unknown_until !== null) {
    lines.push(WHEN_UNKNOWN[spool.free_unknown_until] ?? 'Unknown');
  }

  if (spool.waste_missing) {
    lines.push('Colour-change waste probably not included');
  }

  return lines;
}

export interface Rule {
  label: string;

  words: string;
}

export function rules(view: PageView['rules'], hours: HoursSettings | null): Rule[] {
  const found: Rule[] = [];

  if (hours) {
    found.push({ label: 'Swap plates', words: hoursText(hours) });
  }

  found.push({
    label: 'Overnight',
    words: view.prints_may_run_overnight
      ? view.avoid_night_ends
        ? 'Prints may run overnight, but rather don’t end at night'
        : 'Prints may run and wait on the bed'
      : 'No printing while you sleep',
  });

  found.push({ label: 'Swap time', words: `${formatDuration(view.swap_time_s)} each` });

  if (view.finish_later_s > 0) {
    found.push({
      label: 'Fewer visits',
      words: `May finish up to ${formatDuration(view.finish_later_s)} later to save one.`,
    });
  }

  if (view.fewer_loads) {
    found.push({ label: 'Spools', words: 'Load as few as possible' });
  }

  if (view.avoid_leftovers) {
    found.push({ label: 'Leftovers', words: 'Avoid small leftovers' });
  }

  if (view.first_project_name) {
    found.push({ label: 'Order', words: `${view.first_project_name} goes first` });
  }

  return found;
}

function hoursText({ weekday_hours, weekend_hours }: HoursSettings): string {
  const spans = (lines: { start: string; end: string }[] | null) =>
    lines?.length ? lines.map((line) => `${line.start}–${line.end}`).join(' and ') : 'not set';

  return `Weekdays ${spans(weekday_hours)}, weekends ${spans(weekend_hours)}`;
}
