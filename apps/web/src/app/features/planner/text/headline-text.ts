/** The headline of the accepted plan (D5, "Headline"). The server says which applies. */
import { formatDuration } from '../../../core/format/duration';
import { formatTime, localDay } from '../../../core/format/instant';
import type { HeadlineView } from '../data/page-types';
import { plateLabel } from '../data/timeline-data';
import { shortDay } from './when-text';
import { timeText } from './tentative';

export interface HeadlineWords {
  title: string;

  /** Sentences under it, without the plate's name in bold: see `lead` and `plate`. */
  sentences: string[];
}

/** `onBed`: the print to take off, also when it isn't a plate of the plan. */
export function headlineWords(
  headline: HeadlineView,
  onBed: string | null,
  needsFitCheck = false,
): HeadlineWords {
  const starts = headline.starts
    ? (headline.starts.name ?? plateLabel(headline.starts))
    : 'the next plate';
  const takesOff = headline.takes_off
    ? headline.takes_off.name || 'the print on the bed'
    : (headline.takes_off_name ?? onBed);
  const takeOff = `Take off ${takesOff || 'the print on the bed'}`;
  const start = `start ${starts} from OrcaSlicer`;
  const checkFit = `Check the fit before starting ${starts} from OrcaSlicer.`;
  const late = lateText(headline);
  const timing = late ? [late] : [];

  switch (headline.code) {
    case 'start_now':
      return needsFitCheck
        ? { title: 'Check the fit first', sentences: [checkFit] }
        : { title: `Start ${starts} now`, sentences: ['Start it from OrcaSlicer.'] };
    case 'check_bed':
      return {
        title: 'Check that the bed is empty',
        sentences: headline.starts ? [needsFitCheck ? checkFit : `Then ${start}.`] : [],
      };
    case 'take_it_off': {
      if (headline.starts && needsFitCheck) {
        return { title: takeOff, sentences: [checkFit, ...timing] };
      }

      return {
        title: headline.starts ? `${takeOff}, then ${start}` : takeOff,
        sentences: timing,
      };
    }
    case 'be_back_today':
    case 'be_back_later': {
      const next = !headline.starts
        ? []
        : needsFitCheck
          ? [...(takesOff ? [`${takeOff}.`] : []), checkFit]
          : [takesOff ? `${takeOff} and ${start}.` : `Start ${starts} from OrcaSlicer.`];

      return { title: beBack(headline), sentences: [...next, ...timing] };
    }
    case 'add_slice':
      return { title: `Add the new slice of ${starts}`, sentences: [] };
    case 'no_clock_times':
      return { title: 'No clock times until this print ends', sentences: [] };
    case 'all_printed':
      return { title: 'Scheduled plates finished', sentences: [] };
  }
}

function beBack(headline: HeadlineView): string {
  const time = timeText(formatTime(headline.at), headline.is_tentative, 'sentence');
  const day = localDay(headline.at);

  if (headline.code === 'be_back_today' || day === null) {
    return `Be back at ${time}`;
  }

  return `Be back ${shortDay(day)} at ${time}`;
}

function lateText({ at, latest_arrival_at: latest, be_on_time }: HeadlineView): string | null {
  if (be_on_time) {
    return 'Be on time, the next visit depends on it.';
  }

  if (at === null || latest === null) {
    return null;
  }

  const spare = formatDuration((Date.parse(latest) - Date.parse(at)) / 1000);

  return spare ? `Up to ${spare} later changes nothing.` : null;
}
