/** The sentences of the form and its messages (D6, "Result form" and "Exact copy"). */
import { calendarDay, formatTime } from '../../../core/format/instant';
import { toThousandths } from '../../../core/format/decimal';
import { formatGramsAmount } from '../../ui/numbers/amounts';
import { planMessage, planSentences, stillToDo } from './plan-words';
import type { LeftOut } from './answers';
import type { AttemptView, ResultEffect, ResultFormFacts, SpoolEffect } from './api-types';
import type { LineEntry } from './form-state';
import type { ResultFormInput } from './result-form-types';

export function formTitle(
  use: ResultFormInput['use'],
  said: ResultFormFacts['said'],
  attempt: AttemptView | null,
): string {
  if (use === 'log') {
    return 'Log a print';
  }

  if (use === 'change') {
    return 'Change this print';
  }

  // A print saved as "Don't know yet" is asked again.
  if (attempt?.owner_result === 'unknown') {
    return 'How did it go?';
  }

  switch (said) {
    case 'finished':
      return 'Did it work?';
    case 'failed':
      return 'This print failed';
    case 'cancelled':
      return 'This print was cancelled';
    default:
      return 'How did it go?';
  }
}

export function printName(attempt: AttemptView | null, typed = ''): string {
  return attempt?.label ?? (typed.trim() || 'Unnamed print');
}

/** Grams as they were entered or estimated, with up to two decimals. */
export function grams(value: string | null): string {
  return formatGramsAmount(value, 'used') ?? 'Unknown';
}

function isBelowZero(value: string | null): boolean {
  return (toThousandths(value) ?? 0n) < 0n;
}

function isSameAmount(first: string | null, second: string | null): boolean {
  return toThousandths(first) === toThousandths(second);
}

function spoolSentence(effect: SpoolEffect): string {
  const name = effect.spool.label;
  const { before_g: before, after_g: after } = effect;

  if (effect.is_held) {
    return `New plates can’t use ${name} until you enter its grams or weigh it.`;
  }

  if (after === null) {
    return `${name} stays Unknown.`;
  }

  if (isBelowZero(after)) {
    return `${name} shows “Probably empty”.`;
  }

  const shownAfter = effect.after_is_at_most ? `at most ${grams(after)}` : grams(after);
  const released =
    (toThousandths(effect.released_g) ?? 0n) > 0n
      ? `, and the ${grams(effect.released_g)} this plate reserved there is released`
      : '';

  if (before === null || isSameAmount(before, after)) {
    return `${name} stays ${effect.after_is_at_most ? '' : 'at '}${shownAfter}${released}.`;
  }

  return `${name} goes from ${grams(before)} to ${shownAfter}${released}.`;
}

/** "What this does", above the buttons. */
export function effectSentences(effect: ResultEffect, isResultUnknown: boolean): string[] {
  if (effect.is_saved_as === 'not_counted') {
    return ['Not counted yet, maybe the same as another print'];
  }

  const sentences = effect.spools.map(spoolSentence);

  if (effect.held_unknown_spool) {
    sentences.push(
      'New plates can’t use any spool until you choose the one it used, or weigh them after the print.',
    );
  }

  if (isResultUnknown) {
    sentences.push('Nothing counts as good or failed yet.');
  }

  return [...sentences, ...planSentences(effect)];
}

/** "That's 57 g more than Black A should hold." */
export function overSentence(effect: SpoolEffect): string {
  return `${effect.spool.label} · ${grams(effect.before_g)} left. You entered ${grams(effect.over_by_g)} more.`;
}

export interface SavedMessageInput {
  use: ResultFormInput['use'];

  name: string;

  view: AttemptView;

  /** The last "What this does" of the form, if the server answered it. */
  effect: ResultEffect | null;

  /** A phone leaves the grams out (J15.13). */
  isPhone: boolean;
}

export function savedMessage(input: SavedMessageInput): string {
  const { use, view, effect } = input;
  const message = resultMessage(input);
  const isCounted = !view.waiting_because && view.owner_result !== 'unknown';
  const plan = use !== 'change' && isCounted ? planMessage(effect) : null;

  return plan ? `${message}. ${plan}` : message;
}

function resultMessage(input: SavedMessageInput): string {
  const { use, name, view, effect, isPhone } = input;

  if (view.state === 'running' && view.waiting_because === 'changed') {
    return view.origin === 'observed'
      ? 'Result saved for review. The printer still reports printing. Nothing was taken off.'
      : 'Saved for review when the print ends. Nothing was taken off.';
  }
  if (view.waiting_because === 'same_print') {
    return 'Not counted yet, maybe the same as another print';
  }

  if (use === 'change') {
    return `${name} changed`;
  }

  if (use === 'log') {
    return `${name} logged`;
  }

  if (view.owner_result === 'unknown') {
    return 'Saved, the result is still open';
  }

  if (view.owner_result === 'cancelled') {
    return `${name} confirmed as cancelled`;
  }

  const open = view.owner_result === 'partly_good' ? stillToDo(effect) : null;

  if (open) {
    return `${name} confirmed. ${open}`;
  }

  const held = effect?.spools.find((one) => one.is_held);

  if (held) {
    return `${name} confirmed. New plates can’t use ${held.spool.label} until you enter its grams or weigh it`;
  }

  const atMost = effect?.spools.find((one) => one.after_is_at_most && one.after_g !== null);

  if (atMost) {
    return `${name} confirmed. ${atMost.spool.label} has at most ${grams(atMost.after_g)}, weigh it to be sure`;
  }

  const changed = effect?.spools.find(
    (one) => one.after_g !== null && !isSameAmount(one.before_g, one.after_g),
  );

  if (changed && !isPhone && !isBelowZero(changed.after_g)) {
    return `${name} confirmed, ${changed.spool.label} has ${grams(changed.after_g)} left`;
  }

  return `${name} confirmed`;
}

export interface SwapNote {
  title: string;

  text: string;
}

/** The note above the lines of a slot that was changed during the print (J15.29, J15.30). */
export function swapNote(lines: readonly LineEntry[]): SwapNote | null {
  const changed = lines.filter(
    ({ source }) => source && (source.server.in_slot_from || source.server.in_slot_until),
  );
  const joined = changed.find(({ source }) => source!.server.in_slot_from);

  if (!joined) {
    return null;
  }

  const { server } = joined.source!;
  const slot = server.channel === null ? 'the spool holder' : `slot ${server.channel}`;
  const at = formatTime(server.in_slot_from);
  const together = changed
    .map(({ source }) => source!.server.together_estimate_g)
    .find((value) => !!value);
  const estimate = together
    ? ` The slicer’s ${grams(together)} is for both together, so it isn’t filled in.`
    : '';
  const isUnknown = joined.state.spool === null;

  return {
    title: isUnknown
      ? `You set ${slot} to Unknown at ${at}, during this print`
      : `You changed ${slot} at ${at}, during this print`,
    text: `${isUnknown ? 'Enter the grams of each spool' : 'Both spools may have lost filament. Enter the grams of each'}, or 0 if the print didn’t use it.${estimate}`,
  };
}

/** `"Black A, White and Sage 1"` */
export function listed(names: readonly string[]): string {
  return names.join(', ').replace(/, ([^,]*)$/, ' and $1');
}

/** "Colour-change waste probably not included", while an estimate still stands in a field. */
export function wasteNote(lines: readonly LineEntry[]): string | null {
  const hasEstimate = lines.some(
    ({ state, source }) => state.isSlicerValue && source?.server.waste_missing,
  );

  if (!hasEstimate) {
    return null;
  }

  const names = lines.flatMap(({ state }) => (state.spool ? [state.spool.label] : []));

  return `The print probably used more than these amounts. Weigh ${listed(names)} to know how much.`;
}

/** "183 g before this print", with the slot's times after a change of spool. */
export function lineSubtitle({ state, source }: LineEntry): string {
  const server = source?.server;
  const before =
    server?.before_g && state.spool?.spool_id === server.spool?.spool_id
      ? `${grams(server.before_g)} before ${server.in_slot_from ? 'that' : 'this print'}`
      : '';
  const times: string[] = [];

  if (server?.in_slot_from) {
    times.push(`In slot ${server.channel} from ${formatTime(server.in_slot_from)}`);
  } else if (server?.in_slot_until) {
    times.push(`In slot ${server.channel} until ${formatTime(server.in_slot_until)}`);
  }

  if (state.spool === null && !times.length) {
    return state.channel === null ? '' : `Slot ${state.channel}`;
  }

  return [...times, before].filter(Boolean).join('. ');
}

export function weighedIntro(
  spoolName: string,
  weighedAt: string,
  seenRunning: boolean,
  nowMs = Date.now(),
): string {
  const day = calendarDay(weighedAt, nowMs);
  const prefix = day && day !== 'today' ? day[0].toUpperCase() + day.slice(1) + ' · ' : '';
  const running = seenRunning ? ', while this print was running' : '';

  return `${prefix}You weighed ${spoolName} at ${formatTime(weighedAt)}${running}.`;
}

/** "Whole print: 18 g." after "No" (J35.15, J35.16). */
export function wholePrintText(
  wholeG: string | null,
  firstPartG: string | null,
  afterG: string,
): { lead: string; detail: string } {
  if (wholeG !== null) {
    return {
      lead: `Whole print: ${grams(wholeG)}.`,
      detail: `${grams(firstPartG)} before you weighed it, ${grams(afterG)} after.`,
    };
  }

  return { lead: `Whole print: at least ${grams(afterG)}.`, detail: '' };
}

export function usedAfterLabel(weighedAt: string): string {
  return `Used after ${formatTime(weighedAt)}`;
}

/** Typed grams that aren't in the field any more, because a weighing changed what it asks. */
export function leftOutSentence({ grams: typed, after, spool }: LeftOut): string {
  const amount = `You entered ${typed.trim()} g`;

  // ASSUMPTION(typed-for-other-spool): the sentence with a spool is ours, D6 only has the others.
  if (spool !== undefined) {
    const since = after === null ? '' : ` after ${formatTime(after)}`;

    return `${amount} for ${spool}${since}.`;
  }

  if (after === null) {
    return `${amount} for the whole print.`;
  }

  // ASSUMPTION(earlier-weighing): a saved result doesn't say which weighing it was about.
  return after === 'earlier'
    ? `${amount} for after an earlier weighing.`
    : `${amount} for after ${formatTime(after)}.`;
}
