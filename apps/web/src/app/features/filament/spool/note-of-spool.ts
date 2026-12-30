/**
 * The one note above the figures of a spool: the first that applies, in the order and words of
 * H33.15. An unknown amount has no note.
 */
import { toThousandths } from '../../../core/format/decimal';
import { formatWhen } from '../../../shared/ui/numbers/times';
import { roundedGrams } from '../text/amount-text';
import { HistoryLine, unsurePrintName } from './history-words';
import { SpoolData } from './spool-words';
import { isPositive } from '../text/compare-grams';

export type NoteAction =
  | { kind: 'weigh' }
  | { kind: 'empty_weight' }
  | { kind: 'new_plan' }
  | { kind: 'confirm'; attemptId: string };

export interface SpoolNoteText {
  kind: 'warn' | 'info';

  title: string;

  text: string;

  action: NoteAction | null;
}

const WEIGH: NoteAction = { kind: 'weigh' };

/** `fullDates`: for a sample spool while ages aren't shown. */
export function noteOfSpool(
  data: SpoolData,
  nowMs: number,
  fullDates = false,
  history: readonly HistoryLine[] = [],
): SpoolNoteText | null {
  const { amount } = data.page;

  if (amount.certainty === 'unknown') {
    return null;
  }

  return (
    probablyEmpty(data) ??
    atMost(data, history) ??
    short(data) ??
    rough(data) ??
    oldReading(data, nowMs, fullDates) ??
    notConfirmed(data)
  );
}

function probablyEmpty({ page }: SpoolData): SpoolNoteText | null {
  if (page.amount.certainty !== 'probably_empty') {
    return null;
  }

  const net = toThousandths(page.amount.net_g) ?? 0n;
  const below = net < 0n ? page.amount.net_g!.replace('-', '') : null;
  const start = below ? `The numbers end ${roundedGrams(below, 'reserved')} below nothing. ` : '';

  return {
    kind: 'warn',
    title: 'Probably empty',
    text: `${start}If the spool is empty, mark it as used up.`,
    action: WEIGH,
  };
}

/** Five texts, told apart by what keeps the spool from being sure. */
function atMost({ page }: SpoolData, history: readonly HistoryLine[]): SpoolNoteText | null {
  const { amount, holds } = page;

  if (amount.certainty !== 'at_most' || amount.net_g === null) {
    return null;
  }

  // A weighing during the print, without a reservation for that print.
  let text =
    'You weighed it during a print, so new plates can’t use it yet. ' +
    'Weigh it after the print, or confirm the print.';

  if (holds.some((hold) => hold.phase === 'grams_unknown')) {
    text =
      'How much the last print used is unknown, so new plates can’t use it yet. ' +
      'Weigh it, or enter the grams.';
  } else if (holds.some((hold) => hold.held_as === 'unsplit_total')) {
    text = 'You don’t know how much came off after you weighed it. Weigh it again.';
  } else if (amount.uncounted_weighing_is_reason) {
    // Newest first.
    const unsure = history.find((line) => line.not_counted === 'order_unknown');
    const print = unsurePrintName(unsure?.during_attempt_id ?? null, holds, history);

    text =
      unsure?.during_attempt_id === null
        ? 'Your last weighing isn’t counted because its timing is uncertain.'
        : `Your last weighing isn’t counted, because you weren’t sure if ${print} had started.`;
  } else if (amount.free_unknown_until !== null) {
    text = 'You weighed it during a print. Weigh it again after the print to be sure.';
  }

  const title = `At most ${roundedGrams(amount.net_g, 'onSpool')}`;

  return { kind: 'warn', title, text, action: WEIGH };
}

function short({ page }: SpoolData): SpoolNoteText | null {
  const { short_g: shortG, reserved_g: reserved, short_is_at_least: isAtLeast } = page.amount;

  if (shortG === null || !isPositive(shortG)) {
    return null;
  }

  const atLeast = isAtLeast ? 'At least ' : '';
  const plates = page.holds
    .filter((hold) => hold.held_as === 'reservation' && hold.counts)
    .map((hold) => hold.label ?? 'A plate');
  const needed = roundedGrams(reserved, 'reserved');
  const last = plates.at(-1);
  let text = '';

  if (plates.length === 1) {
    text = `${last} needs ${needed} on this spool.`;
  } else if (plates.length > 1) {
    text = `${plates.slice(0, -1).join(', ')} and ${last} need ${needed} together.`;
  }

  return {
    kind: 'warn',
    title: `${atLeast}${roundedGrams(shortG, 'short')} for your plan`,
    text,
    action: { kind: 'new_plan' },
  };
}

function rough({ page, spool }: SpoolData): SpoolNoteText | null {
  if (page.amount.certainty !== 'rough') {
    return null;
  }

  if (!page.last_weighing?.tare_is_guess) {
    return {
      kind: 'info',
      title: 'Marked as rough',
      text: 'Weigh it before a print that needs most of it.',
      action: WEIGH,
    };
  }

  const grams = spool.saved_tare_g;
  const weight = grams === null ? '' : roundedGrams(grams, 'onSpool');
  const copied = spool.tare_copied_from ? `, copied from ${spool.tare_copied_from}` : '';

  return {
    kind: 'info',
    title: 'The empty weight is a guess',
    text: `${weight}${copied}. Confirm it, and this spool counts as measured.`,
    action: { kind: 'empty_weight' },
  };
}

function oldReading({ page }: SpoolData, nowMs: number, fullDates: boolean): SpoolNoteText | null {
  if (page.amount.certainty !== 'old_reading' || !page.last_weighing) {
    return null;
  }

  const measuredAt = page.last_weighing.measured_at;
  const days = Math.floor((nowMs - Date.parse(measuredAt)) / 86_400_000);
  const title = fullDates
    ? `Weighed ${formatWhen(measuredAt, nowMs, { fullDate: true })!.text}`
    : `Weighed ${days} days ago`;

  return { kind: 'warn', title, text: 'Weigh it again before a long print.', action: WEIGH };
}

function notConfirmed({ page }: SpoolData): SpoolNoteText | null {
  const print = page.holds.find((hold) => hold.phase === 'ended' && hold.print_id !== null);

  if (!print) {
    return null;
  }

  const stays =
    print.grams === null ? '' : `, so its ${roundedGrams(print.grams, 'reserved')} stays reserved`;

  return {
    kind: 'info',
    title: `${print.label ?? 'A print'} isn’t confirmed yet`,
    text: `How much it used is unknown${stays}.`,
    action: { kind: 'confirm', attemptId: print.print_id! },
  };
}
