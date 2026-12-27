/** The sentences of a review that depend on the answer, the print and the pictures (C3, C17). */
import { formatDateTime, formatTime } from '../../../core/format/instant';
import type { InboxDetail } from '../data/alert-types';

export type Answer = 'confirmed' | 'dismissed';

/** From the answer itself: the status of a muted alert says only "Muted". */
export function answerOf({ answer }: Pick<InboxDetail, 'answer'>): Answer | null {
  return answer;
}

/** What the answer leaves alone about the result, which may be there already. */
export function resultLine(alert: Pick<InboxDetail, 'print_of_alert' | 'result_noted'>): string {
  if (alert.result_noted) {
    return `You noted this print as ${alert.result_noted}. Your answer doesn’t change that.`;
  }

  return alert.print_of_alert?.ended_by
    ? 'Your answer doesn’t change the result of the print.'
    : 'Its result stays open until you or the printer report one.';
}

/** The print of this alert still runs, as far as anybody knows. */
export function isPrintRunning(alert: Pick<InboxDetail, 'print_of_alert'>): boolean {
  const print = alert.print_of_alert;

  return print !== null && print.ended_by === null;
}

/** The button once the print has ended: what the printer reported decides it (C17.10, C17.16). */
export function endedAction(
  alert: Pick<InboxDetail, 'print_of_alert' | 'result_noted'>,
): InboxDetail['action'] {
  const print = alert.print_of_alert;

  if (!print || print.ended_by === null) {
    return null;
  }

  if (alert.result_noted) {
    return 'show_print';
  }

  switch (print.state) {
    case 'failed':
    case 'succeeded':
      return 'note_result';
    case 'cancelled':
      return 'enter_filament';
    default:
      return 'say_how_it_went';
  }
}

export function seenItTooText(alert: Pick<InboxDetail, 'print_of_alert' | 'pictures'>): string {
  const hasPictures = alert.pictures.some((picture) => picture.gone_at === null);

  if (!hasPictures) {
    return 'It doesn’t change the result of the print.';
  }

  return isPrintRunning(alert)
    ? 'Keeps the pictures with this print. You note the result when the print ends.'
    : 'Keeps the pictures with this print. It doesn’t change the result of the print.';
}

const PROBLEM_WORDS = {
  loose_strands: 'loose strands',
  lifted_corner: 'a lifted corner',
  part_moved: 'a part off the bed',
};

export function looksFineText(alert: Pick<InboxDetail, 'problem'>): string {
  const what = alert.problem ? PROBLEM_WORDS[alert.problem] : 'this';

  return `Closes it. No more alerts about ${what} during this print.`;
}

/** What the printer itself last said, with its age. Never that the print keeps running. */
export function printerReport({ printer }: Pick<InboxDetail, 'printer'>): string {
  if (!printer || printer.state === null) {
    return 'Unknown';
  }

  const percent = printer.percent === null ? '' : `, ${printer.percent} %`;
  const said = `${printer.state}${percent}`;

  return printer.is_fresh
    ? `${said.charAt(0).toUpperCase()}${said.slice(1)}`
    : `Unknown. Last known at ${formatTime(printer.reported_at)}: ${said}`;
}

export function foundBy(found: string | null): string | null {
  if (found === null) {
    return null;
  }

  if (found === 'recording') {
    return 'Demo recording. A scripted finding, not a real detection';
  }

  return found === 'sample' ? 'Sample AI, no real detection' : found;
}

export function keptWords(alert: InboxDetail): string {
  if (alert.answer === 'confirmed') {
    return 'As long as this print';
  }

  if (alert.pictures_kept_until) {
    return `Until ${formatDateTime(alert.pictures_kept_until)}`;
  }

  return alert.is_demo ? 'As long as the demo data' : 'Until you delete them';
}
