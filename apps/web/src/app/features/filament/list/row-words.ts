/** The short lines of a row, on a computer and on a phone (D4, "Where a state shows"). */
import { formatDate } from '../../../core/format/instant';
import type { AmountOut, SpoolRef } from '../data/filament-types';
import { onSpoolText, reservedText } from '../text/amount-text';
import { freeText } from '../text/free-text';
import type { LastWeighedText } from '../text/state-text';

/** "PETG, black". */
export function kindText(spool: SpoolRef): string {
  return [spool.material ?? 'Material unknown', spool.colour_name?.toLowerCase()]
    .filter(Boolean)
    .join(', ');
}

/** "Measured 2 days ago", "Estimated, weighed 3 days ago", or only "Never weighed". */
export function phoneStateLine(state: LastWeighedText): string {
  const detail = state.beforeRunningPrint
    ? `${state.detail}, ${state.beforeRunningPrint}`
    : state.detail;

  if (state.word === null) {
    return detail;
  }

  if (state.word === 'Measured') {
    return `${state.word} ${detail}`;
  }

  return `${state.word}, ${detail.charAt(0).toLowerCase()}${detail.slice(1)}`;
}

/** "174 g reserved", "None reserved". The list shows the grams alone, without the plates. */
export function phoneReservedText(amount: AmountOut): string {
  return `${reservedText(amount, 1)} reserved`;
}

/** "18 g free"; a shortage and an unknown say enough by themselves. */
export function phoneFreeText(amount: AmountOut): string {
  const free = freeText(amount);

  return !free.isShort && free.text.endsWith(' g') ? `${free.text} free` : free.text;
}

/** "PETG, black. 6 g at the end", for a used up spool on a phone. */
export function usedUpKindText(spool: SpoolRef, amount: AmountOut): string {
  return `${kindText(spool)}. ${onSpoolText(amount)} at the end`;
}

/** "4 Jan 2026". */
export function usedUpDate(retiredAt: string): string {
  return formatDate(retiredAt) ?? '';
}
