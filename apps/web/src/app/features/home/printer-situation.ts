import type { HomeReads } from '../../core/api/quick-contracts';
import { formatDuration } from '../../core/format/duration';
import { formatTime, calendarDay } from '../../core/format/instant';
import { printName } from '../../shared/prints/result-form/words';

type PrinterPage = HomeReads['printer'];
export type Print = NonNullable<PrinterPage['headline']>;

const ENDED = {
  finished: 'Print finished',
  failed: 'Printer reported a failure',
  cancelled: 'Print cancelled',
  ended_unknown: 'Print ended · result unknown',
} as const;

export interface Situation {
  title: string;
  detail?: string;
  action: 'check' | 'view' | 'log';
  print?: Print;
  demo?: boolean;
}

export function printerSituation(
  page: PrinterPage | undefined,
  unavailable: boolean,
): Situation | null {
  const printer = page?.printer;
  const print = page?.headline;
  const state = page?.state;

  if (!unavailable && state === 'no_printer') {
    return null;
  }

  if (unavailable || state === 'status_lost' || state === 'state_unknown') {
    const observed =
      page?.last_known?.received_at ??
      printer?.last_known?.observed_at ??
      printer?.status.observed_at;
    const day = calendarDay(observed, Date.now());
    const time = formatTime(observed);
    const seen = time && day && day !== 'today' ? time + ' · ' + day : time;
    return {
      title: seen ? `Status unknown · last seen ${seen}` : 'Printer status unknown',
      action: 'check',
      demo: printer?.is_demo,
    };
  }

  if (state && state in ENDED) {
    // A confirmed print with unknown grams stays available in review.
    const action = print && print.owner_result === null ? 'log' : 'view';
    const end = formatTime(print?.end_seen ? print.ended_by : null);
    const title = ENDED[state as keyof typeof ENDED];

    return {
      title: end ? `${title} · ${end}` : title,
      detail: print ? printName(print) : undefined,
      action,
      print: print ?? undefined,
      demo: print?.is_demo ?? printer?.is_demo,
    };
  }

  if (state === 'printing' || state === 'preparing' || state === 'paused') {
    const parts = [
      { printing: 'Printing', preparing: 'Preparing', paused: 'Printer paused' }[state],
    ];

    const progress = page?.progress_pct;

    if (progress != null && progress >= 0 && progress <= 100) {
      parts.push(`${Math.round(progress)}%`);
    }

    const remaining = printer?.remaining_s;
    const duration =
      state === 'printing' && remaining?.state === 'fresh' ? formatDuration(remaining.value) : null;

    if (duration) {
      parts.push(`≈${duration} left`);
    }

    return {
      title: parts.join(' · '),
      detail: print ? printName(print) : (printer?.job_label ?? undefined),
      action: 'view',
      demo: print?.is_demo ?? printer?.is_demo,
    };
  }

  if (state === 'connecting' || state === 'no_free_connection' || state === 'paused_by_owner') {
    const title = {
      connecting: 'Looking for the printer',
      no_free_connection: 'Printer connection busy',
      paused_by_owner: 'Monitoring paused',
    }[state];

    return { title, action: 'view', demo: printer?.is_demo };
  }

  return null;
}
