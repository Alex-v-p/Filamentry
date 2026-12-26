import { amount, weighing } from '../text/test-amounts';
import { SpoolRow, findRows, offeredRows, slotDetail, weighDetail } from './spool-options';

function row(label: string, changes: Partial<SpoolRow> = {}, demo = false): SpoolRow {
  return {
    spool: {
      id: label,
      code: 'B-05',
      label,
      material: 'PETG',
      colour_name: 'black',
      colour_hex: '#111111',
      derived_colour_name: null,
      is_demo: demo,
    },
    brand: null,
    amount: amount({ net_g: '158' }),
    reserved_plates: 0,
    cannot_be_used_up: null,
    last_weighing: weighing(),
    needs_weighing: false,
    why_not_free: null,
    is_before_running_print: false,
    slot: null,
    ...changes,
  };
}

const rows = [row('Sample', {}, true), row('Black B')];
const names = (found: SpoolRow[]) => found.map((one) => one.spool.label);

describe('the spools of a picker', () => {
  it('offers only the kind of the print, and the own ones first when it offers both', () => {
    expect(names(offeredRows(rows, 'own'))).toEqual(['Black B']);
    expect(names(offeredRows(rows, 'demo'))).toEqual(['Sample']);
    expect(names(offeredRows(rows, 'both'))).toEqual(['Black B', 'Sample']);
  });

  it.each(['b05', 'B-05', 'black petg'])('finds a spool by "%s"', (typed) => {
    expect(findRows([row('Black B')], typed)).toHaveLength(1);
  });

  it('says where a spool stands when it is chosen for a slot', () => {
    const inSlot = row('Black A', { slot: { slot_kind: 'feeder', channel: 1 } });

    expect(slotDetail(inSlot, false)).toBe('Already in slot 1');
    expect(slotDetail(row('Black C'), true)).toBe('PETG, 158 g left, on the shelf');
  });

  it('says that a spool was never weighed', () => {
    expect(weighDetail(row('Sage 1', { last_weighing: null }), Date.now(), false)).toBe(
      'PETG, never weighed',
    );
  });

  it('gives the date in place of an age while ages are not shown', () => {
    const weighed = row('Sample', {}, true);
    const year = weighed.last_weighing!.measured_at.slice(0, 4);

    expect(weighDetail(weighed, Date.now(), true)).toContain(year);
    expect(weighDetail(weighed, Date.now(), true)).not.toContain('ago');
    expect(weighDetail(weighed, Date.now(), false)).not.toContain(year);
  });
});
