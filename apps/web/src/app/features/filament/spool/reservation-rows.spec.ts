import { amount } from '../text/test-amounts';
import type { components } from '../../../core/api/generated/api';
import { reservationRows } from './reservation-rows';
import { expectedCaption, freeCaption, reservedCaption } from './spool-words';
import { hold, spoolData } from './test-spool';

const OTHER_SPOOL = { ...spoolData().page.spool, id: 'black-c', label: 'Black C' };

function now(...holds: Parameters<typeof hold>[0][]): string[] {
  return reservationRows(spoolData({ holds: holds.map(hold) }).page, NOW).map((row) => row.now);
}

type PlannedPrint = components['schemas']['PlannedPrintOut'];

const NOW = '2026-01-15T17:16:00Z';

function planned(changes: Partial<PlannedPrint> = {}): PlannedPrint {
  return {
    planned_run_id: 'run-1',
    plate_id: 'plate-1',
    number: '01',
    name: 'Clip and sleeve tests',
    part_names: ['Clip test', 'Sleeve test'],
    project_id: null,
    project_name: null,
    place: 1,
    copy_number: 1,
    try_number: 1,
    starts_at: '2026-01-15T18:16:00Z',
    latest_start_at: null,
    has_started: false,
    is_next: true,
    is_tentative: false,
    is_demo: false,
    lines: [],
    ...changes,
  };
}

function firstRow(changes: Partial<PlannedPrint>) {
  const holds = [hold({ held_as: 'reservation', planned: planned(changes) })];

  return reservationRows(spoolData({ holds }).page, NOW)[0];
}

describe('the plate and start of a planned row', () => {
  it('names the plate and says when it starts', () => {
    expect(firstRow({})).toMatchObject({
      plate: '01 Clip and sleeve tests',
      parts: 'Clip test, Sleeve test',
      starts: 'Today, 19:16',
    });
  });

  it('says when a start may still move or is unknown', () => {
    expect(firstRow({ is_tentative: true }).starts).toBe('Today, about 19:16, tentative');
    expect(firstRow({ starts_at: null }).starts).toBe('Unknown');
  });

  it('gives no start to a print outside the plan', () => {
    expect(firstRow({ place: 0 }).starts).toBe('');
  });
});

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
