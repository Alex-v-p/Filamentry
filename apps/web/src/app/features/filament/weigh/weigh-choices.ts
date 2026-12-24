/** The radios of the two questions that need an answer: when, and whether a print used it. */
import { onSpoolText, roundedGrams } from '../text/amount-text';
import type { PrintInQuestion, WeighPreview } from './weigh-types';
import type { Choice, Choices, Message, WeighState } from './weigh-view-types';
import { grams, holdOfPrint, printName } from './weigh-words';

export function choicesOf(state: WeighState): Choices | null {
  const preview = state.preview ?? state.asked;

  if (!preview) {
    return null;
  }

  if (state.running) {
    return whenChoices(preview, state.running);
  }

  return state.measured ? useChoices(state, state.measured, preview) : null;
}

function whenChoices(preview: WeighPreview, running: PrintInQuestion): Choices {
  const before = preview.before;
  const shows =
    before.certainty === 'unknown' || before.net_g === null
      ? 'The amount stays Unknown.'
      : `The spool shows “At most ${grams(before.net_g)}”`;
  const options: Choice[] = [
    { value: 'before_start', text: 'Before the print started', detail: null },
    {
      value: 'after_start',
      text: 'After it started',
      detail: 'The rest of the print will still come off',
    },
  ];

  if (running.can_have_ended) {
    options.push({
      value: 'after_end',
      text: 'After it ended',
      detail: 'The whole print is already in this weighing',
    });
  }

  options.push({
    value: 'not_sure',
    text: 'I’m not sure',
    detail: `The weighing is kept but not counted. ${shows}`,
  });

  const notes: Message[] = [];

  if (running.can_have_ended) {
    notes.push({
      title: 'Filamentry doesn’t know if the print has ended',
      text: 'Until you say so, it counts as still printing.',
    });
  }

  if (!running.has_estimate) {
    notes.push({
      title: `New plates can’t use ${preview.spool.label} yet`,
      text: 'Weigh it after the print, or confirm the print.',
    });
  }

  return { kind: 'when', intro: null, legend: 'When did you weigh it?', options, notes };
}

function useChoices(state: WeighState, print: PrintInQuestion, preview: WeighPreview): Choices {
  const used = preview.used_g === null ? 'grams' : grams(preview.used_g);
  const held = holdOfPrint(preview.holds, print.attempt_id)?.grams ?? null;
  const name = preview.spool.label;
  const stays = 'The print stays in “Prints to confirm”';
  const notes: Message[] = [];

  if (preview.after) {
    const ends = onSpoolText(preview.after);

    notes.push({
      title: `Either way ${name} ends at ${ends}. Nothing is taken off twice.`,
      text: null,
    });
  }

  if (preview.other_spool_stays_open && state.useForPrint) {
    notes.push({ title: 'The other spool stays open.', text: null });
  }

  return {
    kind: 'use',
    intro: {
      title: `This looks like ${used} used by ${printName(print)}`,
      text: `It’s the only print on ${name} since you last weighed it.`,
    },
    legend: `Save the ${used} with that print?`,
    options: [
      { value: 'yes', text: 'Yes, that print used it', detail: null },
      {
        value: 'no',
        text: 'No, only save the weight',
        detail: held
          ? `${stays}. Its ${roundedGrams(held, 'reserved')} no longer makes the free grams lower`
          : stays,
      },
    ],
    notes,
  };
}
