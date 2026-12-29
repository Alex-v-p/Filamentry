/**
 * From the server's question to the texts and buttons of the panel: the one table of D4, "Which
 * question comes with a weighing". It works nothing out; every amount and every question is the
 * server's.
 */
import { formatTime } from '../../../core/format/instant';
import { onSpoolText, roundedGrams } from '../text/amount-text';
import { buttonsOf } from './weigh-buttons';
import { choicesOf } from './weigh-choices';
import { resultOf } from './weigh-result';
import type { PrintInQuestion, WeighPreview } from './weigh-types';
import type { Message, Result, WeighState, WeighView } from './weigh-view-types';
import { differenceText, neededByPlate, unconfirmedText } from './weigh-words';

export type * from './weigh-view-types';

export function weighView(state: WeighState): WeighView {
  const { preview, running, measured } = state;
  const question = preview?.question ?? null;
  const choices = choicesOf(state);
  const message = messageOf(state);
  const isAnswered = !running || state.when !== null;
  const result = preview && !message && isAnswered && preview.after ? resultOf(state) : null;

  return {
    context: running ? contextOf(running, state.slot) : null,
    fieldProblem: question === 'below_empty' ? belowEmpty(preview!) : null,
    choices,
    message,
    result,
    room: result || message ? null : roomOf(state),
    summary: preview && !message && !measured && !running ? summaryOf(preview) : null,
    buttons: buttonsOf(state),
  };
}

/** The height of the result, from the answer that the question came with. */
function roomOf(state: WeighState): Result | null {
  const { asked, running } = state;

  return running && asked?.after ? resultOf({ ...state, preview: asked }) : null;
}

function contextOf(running: PrintInQuestion, slot: number | null): string | null {
  const since = formatTime(running.started_at);

  if (since === null) {
    return null;
  }

  if (!running.is_certain) {
    return `May be in use since ${since}`;
  }

  return slot === null ? `Printing since ${since}` : `In slot ${slot}, printing since ${since}`;
}

function belowEmpty(preview: WeighPreview): Message {
  const below = preview.below_empty_by_g && roundedGrams(preview.below_empty_by_g, 'onSpool');

  return {
    title: below ? `That’s ${below} less than the empty spool.` : 'Below the empty weight.',
    text: 'You can save the reading. It won’t change the amount left.',
  };
}

/** The question that takes the place of the result: heavier, short, or prints not confirmed. */
function messageOf({ preview, running }: WeighState): Message | null {
  const question = preview?.question;

  if (!running && preview?.not_counted === 'order_unknown') {
    return { title: 'Timing uncertain', text: 'This reading won’t change stock.' };
  }

  const isShown =
    question === 'heavier' || question === 'short' || question === 'unconfirmed_prints';

  if (!preview?.after || !isShown) {
    return null;
  }

  const left = onSpoolText(preview.after);
  const difference = differenceText(preview.delta_g);
  const changed = difference === null ? `${left} left` : `${left} left, ${difference}`;

  switch (question) {
    case 'heavier':
      return { title: changed, text: 'Check the spool and the reading.' };
    case 'short': {
      const short = roundedGrams(preview.after.short_g ?? '0', 'short').replace(/ short$/, '');
      const atLeast = preview.after.short_is_at_least ? 'at least ' : '';

      return {
        title: `${left} left, ${atLeast}${short} short for your plan`,
        text: running ? null : neededByPlate(preview.holds),
      };
    }
    default:
      return { title: changed, text: unconfirmedText(preview) };
  }
}

function summaryOf(preview: WeighPreview): string | null {
  if (!preview.after) {
    return null;
  }

  const difference = differenceText(preview.delta_g);
  const works =
    preview.plan?.still_fits === true &&
    Number(preview.after.reserved_g) > 0 &&
    preview.after.free_g !== null &&
    !preview.after.reserved_misses_waste &&
    !(Number(preview.after.short_g ?? 0) > 0);
  const left = `${onSpoolText(preview.after)} left`;
  const sentence = difference === null ? `${left}.` : `${left}, ${difference}.`;

  return works ? `${sentence} Your plan still works.` : sentence;
}
