/** Everything a row says about one spool, so that the two forms of the list only draw it. */
import type { IconName } from '../../../shared/ui/icon/icons';
import type { StatusKind } from '../../../shared/ui/feedback';
import type { SpoolRow } from '../data/held-rows';
import { onSpoolText, reservedText, reservedWasteNote, scaleText } from '../text/amount-text';
import { LeftText, freeText } from '../text/free-text';
import { Certainty, LastWeighedText, TimeFacts, lastWeighedText } from '../text/state-text';
import { phoneRowStateText } from '../text/state-text';
import { kindText, phoneFreeText, phoneReservedText, phoneStateLine } from './row-words';

const STATE_LOOK: Record<Certainty, { kind: StatusKind; icon: IconName }> = {
  measured: { kind: 'ok', icon: 'check' },
  old_reading: { kind: 'warn', icon: 'clock' },
  at_most: { kind: 'warn', icon: 'scale' },
  probably_empty: { kind: 'warn', icon: 'warn' },
  rough: { kind: 'none', icon: 'info' },
  estimated: { kind: 'none', icon: 'info' },
  unknown: { kind: 'none', icon: 'q' },
};

export interface RowView {
  row: SpoolRow;

  netGrams: number | null;

  reservedGrams: number;

  kind: string;

  onSpool: string;

  scale: string | null;

  reserved: string;

  wasteNote: string | null;

  free: LeftText;

  state: LastWeighedText;

  look: { kind: StatusKind; icon: IconName };

  phoneState: string;

  phoneReserved: string;

  phoneFree: string;
}

export function rowView(row: SpoolRow, time: TimeFacts): RowView {
  const { amount } = row;
  const facts = {
    certainty: amount.certainty,
    lastWeighing: row.last_weighing,
    isBeforeRunningPrint: row.is_before_running_print,
  };

  return {
    row,
    netGrams: amount.net_g === null ? null : Number(amount.net_g),
    reservedGrams: Number(amount.reserved_g),
    kind: kindText(row.spool),
    onSpool: onSpoolText(amount),
    scale: scaleText(amount, row.last_weighing),
    reserved: reservedText(amount, 1),
    wasteNote: reservedWasteNote(amount),
    free: freeText(amount),
    state: lastWeighedText(facts, time),
    look: STATE_LOOK[amount.certainty],
    phoneState: phoneStateLine(phoneRowStateText(facts, time)),
    phoneReserved: phoneReservedText(amount),
    phoneFree: phoneFreeText(amount),
  };
}
