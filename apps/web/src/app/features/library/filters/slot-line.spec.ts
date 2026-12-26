import { LoadedSpools, slotLine } from './slot-line';

type Slot = LoadedSpools['holder'];

const spool = (label: string, channel: number | null = 1): Slot => ({
  slot_kind: channel === null ? 'external' : 'feeder',
  channel,
  content: 'spool',
  spool: { spool_id: label, label, code: null },
});

const slot = (content: 'empty' | 'unknown', channel: number | null = 1): Slot => ({
  slot_kind: channel === null ? 'external' : 'feeder',
  channel,
  content,
  spool: null,
});

function loaded(slots: Slot[], changes: Partial<LoadedSpools> = {}): LoadedSpools {
  return {
    source: 'demo',
    has_printer: true,
    slots_known: true,
    slots,
    holder: slot('empty', null),
    can_be_chosen: true,
    ...changes,
  };
}

describe('slotLine', () => {
  it('names the spools when every slot is known, without the empty ones', () => {
    const line = slotLine(loaded([spool('Black A'), spool('White', 2), slot('empty', 3)]));

    expect(line).toBe('Black A and White');
  });

  it('never leaves an unknown slot or holder unsaid', () => {
    expect(slotLine(loaded([spool('Black A'), slot('unknown', 4)]))).toBe(
      'Black A. Slot 4 is unknown.',
    );
    expect(slotLine(loaded([spool('Black A'), slot('unknown', 3), slot('unknown', 4)]))).toBe(
      'Black A. Slots 3 and 4 are unknown.',
    );
    expect(slotLine(loaded([spool('Black A')], { holder: slot('unknown', null) }))).toBe(
      'Black A. The spool holder is unknown.',
    );
  });

  it('says when all slots are empty, and when all are unknown', () => {
    const empty = loaded([slot('empty'), slot('empty', 2)]);
    const unknown = loaded([slot('unknown')], { holder: slot('unknown', null) });

    expect(slotLine(empty)).toBe('All slots are empty.');
    expect(slotLine(unknown)).toBe('All slots are unknown.');
    expect(slotLine(loaded([], { slots_known: false }))).toBe('All slots are unknown.');
  });

  it('never passes off slots that the printer didn’t report as empty', () => {
    const unreported = { slots_known: false };

    expect(slotLine(loaded([spool('Black A')], unreported))).toBe(
      'Black A. The other slots are unknown.',
    );
    expect(slotLine(loaded([], { ...unreported, holder: spool('Black A', null) }))).toBe(
      'Black A. The other slots are unknown.',
    );
  });

  it('counts only the spool holder without a printer', () => {
    const noPrinter = { has_printer: false };

    expect(slotLine(loaded([], { ...noPrinter, holder: spool('Black A', null) }))).toBe(
      'Black A, on the spool holder. No printer connected.',
    );
    expect(slotLine(loaded([], noPrinter))).toBe('No printer connected.');
  });
});
