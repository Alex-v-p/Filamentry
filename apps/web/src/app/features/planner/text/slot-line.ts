/**
 * What to do with the slots for one print (docs/design/D5.md, "What the slot line says"). The same
 * words on every page, in the calendar file and in alerts.
 */

export type SlotStep =
  | { code: 'loaded' }
  | { code: 'empty'; spool: string; slot: number }
  | { code: 'unknown'; spool: string; slot: number }
  | { code: 'taken'; spool: string; slot: number; takeOut: string };

type Table = {
  [Code in SlotStep['code']]: (step: Extract<SlotStep, { code: Code }>) => string | null;
};

const TABLE: Table = {
  loaded: () => null,
  empty: ({ spool, slot }) => `Load ${spool} in slot ${slot}`,
  unknown: ({ spool, slot }) => `Check that slot ${slot} is empty, then load ${spool}`,
  taken: ({ spool, slot, takeOut }) => `Take ${takeOut} out of slot ${slot}, load ${spool}`,
};

/** Null when there is nothing to do. `spool` is the name with its short code. */
export function slotLine(step: SlotStep): string | null {
  return (TABLE[step.code] as (step: SlotStep) => string | null)(step);
}
