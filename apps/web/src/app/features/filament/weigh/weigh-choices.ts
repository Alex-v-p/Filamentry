/** Optional placement of the reading during a print. */
import { whenAnswers } from '../text/when-answers';
import type { PrintInQuestion, WeighPreview } from './weigh-types';
import type { Choice, Choices, Message, WeighState } from './weigh-view-types';
import { grams } from './weigh-words';

export function choicesOf(state: WeighState): Choices | null {
  const preview = state.preview ?? state.asked;

  if (!preview) {
    return null;
  }

  if (state.running) {
    return whenChoices(preview, state.running, state.when === 'after_end');
  }

  return null;
}

function whenChoices(preview: WeighPreview, running: PrintInQuestion, hasEnded: boolean): Choices {
  const before = preview.before;
  const shows =
    before.certainty === 'unknown' || before.net_g === null
      ? 'The amount stays Unknown.'
      : `The spool shows “At most ${grams(before.net_g)}”`;
  const options: Choice[] = whenAnswers(running.can_have_ended).map((answer) =>
    answer.value === 'not_sure'
      ? { ...answer, detail: `The weighing is kept but not counted. ${shows}` }
      : answer,
  );

  const notes: Message[] = [];

  // "After it ended" answers both notes: the print is over, and the weight counts.
  if (running.can_have_ended && !hasEnded) {
    notes.push({
      title: 'Filamentry doesn’t know if the print has ended',
      text: 'Until you say so, it counts as still printing.',
    });
  }

  if (!running.has_estimate && !hasEnded) {
    notes.push({
      title: `New plates can’t use ${preview.spool.label} yet`,
      text: 'Weigh it after the print, or confirm the print.',
    });
  }

  return { kind: 'when', intro: null, legend: 'When did you weigh it?', options, notes };
}
