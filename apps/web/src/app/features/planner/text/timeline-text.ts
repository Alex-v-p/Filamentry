/** What the timeline picture says, in words. */
import { formatTime, localDay } from '../../../core/format/instant';
import type { TimelineBar } from '../data/plan-types';
import { dayMonth, shortDay } from './when-text';

export function timelineDescription(bars: readonly TimelineBar[]): string {
  const prints = bars.map((bar) => {
    const day = localDay(bar.startAt);
    const from = day ? `${shortDay(day)} ${dayMonth(day)} ${formatTime(bar.startAt)}` : 'unknown';
    const endDay = localDay(bar.endsAt);
    const to =
      bar.endsAt === null || endDay === null
        ? 'an unknown time'
        : `${endDay === day ? '' : `${shortDay(endDay)} `}${formatTime(bar.endsAt)}`;
    const fit = bar.waitsForFit ? ', if it fits' : '';

    return `${bar.label}, ${from} to ${to}${fit}.`;
  });

  return ['Day by day plan.', ...prints].join(' ');
}
