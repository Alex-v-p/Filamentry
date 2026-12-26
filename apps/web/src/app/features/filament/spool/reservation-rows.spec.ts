import { amount } from '../text/test-amounts';
import { reservationRows } from './reservation-rows';
import { expectedCaption, freeCaption, reservedCaption } from './spool-words';
import { hold, spoolData } from './test-spool';

const OTHER_SPOOL = { ...spoolData().page.spool, id: 'black-c', label: 'Black C' };

function now(...holds: Parameters<typeof hold>[0][]): string[] {
  return reservationRows(spoolData({ holds: holds.map(hold) }).page).map((row) => row.now);
}

describe('the rows of "Reserved for your plan"', () => {
  const planned = { held_as: 'reservation' as const, planned_run_id: 'run-1' };
  const shared = { ...planned, other_spools: [OTHER_SPOOL] };

  it('says nothing for a plate that hasn’t started', () => {
    expect(now(planned)).toEqual(['']);
  });

  // The print is on the other spool, so this spool's holds can't tell whether it ended.
  it('claims no end for a plate that prints from another spool', () => {
    const elsewhere = { ...shared, phase: 'on_another_spool' as const };
    const unrelated = { phase: 'running' as const, label: 'Another print' };

    expect(now(elsewhere)).toEqual(['']);
    expect(now(elsewhere, unrelated)[0]).toBe('');
  });

  it('says where a plate is printing, or printed, once the server knows', () => {
    const elsewhere = { ...shared, phase: 'on_another_spool' as const };

    expect(now({ ...elsewhere, other_phase: 'running' })).toEqual([
      'Printing from Black C, released when you confirm',
    ]);
    expect(now({ ...elsewhere, other_phase: 'ended' })).toEqual([
      'Printed from Black C, confirm it',
    ]);
  });

  it('says that a failed print is already in the weighing', () => {
    const seen = { ...planned, phase: 'ended' as const, counts: false, result: 'failed' as const };

    expect(now(seen)).toEqual(['Failed, not confirmed. Already in the weighing']);
  });

  it('names the planned spool while the print runs here, and after it ended', () => {
    expect(now({ ...shared, phase: 'running' })).toEqual(['Printing now, planned on Black C']);
    expect(now({ ...shared, phase: 'ended' })).toEqual(['Printed, planned on Black C, confirm it']);
  });

  it('marks a print outside the plan', () => {
    expect(now({ held_as: 'linked_estimate', phase: 'running' })).toEqual(['Not in your plan']);
  });

  it('says that a later weighing already saw the loss, and doesn’t deny the plan', () => {
    const counted = { ...planned, phase: 'ended' as const, counts: false };
    const data = spoolData({ amount: amount({ reserved_g: '0' }), holds: [hold(counted)] });

    expect(now(counted)).toEqual(['Already in the weighing']);
    expect(reservedCaption(data.page)).toBe('');
    expect(expectedCaption(data.page)).toBe('');
    expect(freeCaption(data.page)).toBe('');
  });

  it('writes one plate as one plate', () => {
    const data = spoolData({ amount: amount({ reserved_g: '150' }), holds: [hold(planned)] });

    expect(reservedCaption(data.page)).toBe('For 1 plate');
  });
});
