/** What the toast says after a weighing was stored. */
import type { WeighResult } from '../data/filament-types';
import { exactGrams, onSpoolText, roundedGrams } from '../text/amount-text';
import { SCALE_WEIGHT, readGrams } from './grams-entry';

export interface SavedMessage {
  text: string;

  /** The empty weight was left open, so the toast offers "Enter it" instead of "Undo". */
  asksEmptyWeight: boolean;

  /** The plan is short now, so the toast offers a new one; Undo stays in Activity (H17.6). */
  offersNewPlan?: boolean;
}

export function savedMessage(result: WeighResult, typedGrams: string): SavedMessage {
  const name = result.spool.label;
  const left = onSpoolText(result.after);
  const message = (text: string): SavedMessage => ({ text, asksEmptyWeight: false });
  const alreadyConfirmed = result.saved_with && result.saved_with.used_g === null;
  const gross = readGrams(typedGrams, SCALE_WEIGHT).value;
  const saved = gross === null ? 'Reading saved' : `${exactGrams(gross)} saved`;

  if (result.not_counted === 'empty_weight_unknown') {
    return {
      text: `${name}: ${saved} · Empty weight unknown. Stock unchanged.`,
      asksEmptyWeight: true,
    };
  }

  if (result.not_counted === 'order_unknown') {
    const amount = left.replace(/^At most/, 'at most');

    return message(`${name}: ${saved} · Timing uncertain. Still ${amount}.`);
  }

  if (result.not_counted === 'undone') {
    return message(`${name} · This reading was undone.`);
  }

  if (result.not_counted) {
    return message(`${name}: ${saved} · Below empty weight. Stock unchanged.`);
  }

  if (alreadyConfirmed) {
    const print = result.saved_with!.name ?? 'The print';

    return message(`${print} was already confirmed. ${name}: ${left} left`);
  }

  const short = result.after.short_g;

  if (short !== null && Number(short) > 0) {
    const grams = roundedGrams(short, 'short').replace(/ short$/, '');
    const atLeast = result.after.short_is_at_least ? 'at least ' : '';

    return {
      ...message(`${name}: ${left} left, ${atLeast}${grams} short for your plan`),
      offersNewPlan: result.plan !== null,
    };
  }

  return message(`${name}: ${left} left`);
}
