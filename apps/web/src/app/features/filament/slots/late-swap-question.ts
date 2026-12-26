/** What to ask about confirmed prints after a slot change was saved (H33.7). */
import type { LateSwapData } from './late-swap-dialog';
import type { SlotValues } from './slot-form';
import type { SlotChanged } from './slot-types';
import { momentWords, shortMoment } from './slot-words';

/** Null when there is nothing to ask. `slot` is "slot 1" or "the spool holder". */
export function lateSwapQuestion(
  changed: SlotChanged,
  saved: Pick<SlotValues, 'spoolId' | 'spoolName'>,
  slot: string,
  nowMs: number,
): LateSwapData | null {
  const { confirmed_prints: prints, grams_can_move_to: toSpool, since } = changed;

  if (!prints.length || !toSpool) {
    return null;
  }

  if (toSpool.id === saved.spoolId) {
    const sinceWords = since ? ` since ${shortMoment(since, nowMs)}` : '';

    return {
      prints,
      toSpool,
      since: `${toSpool.label} was in ${slot}${sinceWords}.`,
      startsSeenAtMs: null,
    };
  }

  // The saved spool only went in later, so the grams would go to the one from before it.
  const sinceWords = since ? ` since ${momentWords(since, nowMs)}` : '';

  return {
    prints,
    toSpool,
    since: `${saved.spoolName} was in ${slot}${sinceWords}, ${toSpool.label} before that.`,
    startsSeenAtMs: nowMs,
  };
}
