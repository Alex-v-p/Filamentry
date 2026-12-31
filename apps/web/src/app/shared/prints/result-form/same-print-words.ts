/** The words of "The same print?" (J8.4, J35.7). */
import { formatTime } from '../../../core/format/instant';
import type { AttemptView, ResultFormFacts } from './api-types';

type Question = NonNullable<ResultFormFacts['same_print']>;

export function questionTitle(question: Question): string {
  return question.kind === 'by_hand'
    ? 'These two may be one print'
    : 'New print, or still the same?';
}

export function questionIntro(question: Question, attempt: AttemptView | null): string {
  if (question.kind === 'by_hand') {
    return 'You logged one by hand, the printer reported the other. Their times overlap.';
  }

  const name = question.other_name ?? attempt?.label;
  const from = formatTime(question.other_ended_by);
  const to = formatTime(attempt?.started_at);
  const gap = from && to ? ` after a gap from ${from} to ${to}` : '';
  const what = name ? `“${name}” started again` : 'A print without a name started again';

  return `${what}${gap}. We recorded a second print. If it’s the same one, the two become one and nothing is taken off twice.`;
}

export function whatMergingDoes(question: Question): string {
  switch (question.runs) {
    case 'running':
      return 'It’s still printing, so you confirm it again when it ends.';
    case 'not_known':
      return 'We can’t tell whether it’s still printing. You confirm it once more when the end is known.';
    default:
      return 'It has ended, so you confirm it once more.';
  }
}

export function mergeButtons(question: Question): { merge: string; apart: string } {
  return question.kind === 'by_hand'
    ? { merge: 'Merge them', apart: 'They’re two prints' }
    : { merge: 'It’s the same one', apart: 'It’s a new print' };
}

export function hasResult(print: AttemptView | null): boolean {
  return !!print && (print.owner_result !== null || print.waiting_because !== null);
}
