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
export function headlineWords(headline: HeadlineView, onBed: string | null): HeadlineWords {
  const starts = headline.starts
    ? (headline.starts.name ?? plateLabel(headline.starts))
    : 'the next plate';
  const takesOff = headline.takes_off
    ? (headline.takes_off.name ?? plateLabel(headline.takes_off))
    : onBed;
  const action = takesOff ? `Take off ${takesOff} and start` : 'Start';
  const next = headline.starts ? [`${action} ${starts} from OrcaSlicer.`] : [];
  const late = lateText(headline);
  const needed = late ? [...next, late] : next;

  switch (headline.code) {
    case 'start_now':
      return { title: `Start ${starts} now`, sentences: ['Start it from OrcaSlicer.'] };
    case 'check_bed':
      return {
        title: 'Check that the bed is empty',
        sentences: headline.starts ? [`Then start ${starts} from OrcaSlicer.`] : [],
      };
    case 'take_it_off': {
      const takeOff = `Take off ${takesOff ?? 'the print on the bed'}`;
      const title = headline.starts ? `${takeOff}, then start ${starts} from OrcaSlicer` : takeOff;

      return { title, sentences: late ? [late] : [] };
    }
    case 'be_back_today':
    case 'be_back_later':
      return { title: beBack(headline), sentences: needed };
    case 'add_slice':
      return { title: `Add the new slice of ${starts}`, sentences: [] };
    case 'no_clock_times':
      return { title: 'No clock times until this print ends', sentences: [] };
    case 'all_printed':
      return { title: 'All plates are printed', sentences: [] };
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
