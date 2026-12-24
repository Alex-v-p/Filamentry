import { amount } from '../text/test-amounts';
import { hold, spoolData } from '../spool/test-spool';
import { emptyWeightNote, planAfterMoveText, stillFitsSentence } from './plan-words';

function page(
  changes: Parameters<typeof amount>[0] = {},
  running: Parameters<typeof hold>[0] | null = null,
) {
  const holds = running ? [hold({ phase: 'running', label: 'Two-tone label', ...running })] : [];

  return spoolData({ amount: amount({ reserved_g: '150', ...changes }), holds }).page;
}

/** What the server says is on the spool after the change, with 150 g reserved. */
function leaves(net_g: string, changes: Parameters<typeof amount>[0] = {}) {
  return amount({ net_g, reserved_g: '150', short_g: '0', ...changes });
}

/** Weighed during a print that has a reservation of its own: every figure is a bound. */
const DURING_A_PRINT = {
  certainty: 'at_most',
  is_upper_bound: true,
  free_g: null,
  free_unknown_until: 'print_ends',
} as const;

describe('what a new amount means for the plan', () => {
  it('never says plainly that it fits when colour-change waste is missing', () => {
    const missing = page({ reserved_misses_waste: true });

    expect(stillFitsSentence(missing, '192')).toContain('without colour-change waste');
    expect(emptyWeightNote(missing, leaves('192', { reserved_misses_waste: true }))).toMatchObject({
      kind: 'info',
      title: 'Still fits, without colour-change waste.',
    });
  });

  it('says nothing while a print that was weighed halfway leaves it open', () => {
    const open = page({ free_unknown_until: 'print_ends' });

    expect(stillFitsSentence(open, '192')).toBeNull();
    expect(emptyWeightNote(open, leaves('90', DURING_A_PRINT))).toBeNull();
  });

  it('names the running print only when it has no estimate', () => {
    const without = page({}, { held_as: 'whole_spool' });
    const reserved = page({}, { held_as: 'reservation' });

    expect(stillFitsSentence(without, '192')).toContain('but Two-tone label is using Black A');
    expect(stillFitsSentence(reserved, '192')).toBe('Your plan needs 150 g and still fits.');
    expect(emptyWeightNote(reserved, leaves('192'))?.text).toBe('It needs 150 g.');
  });

  it('warns how short the new empty weight makes the plan', () => {
    const planned = spoolData({
      holds: [
        hold({ held_as: 'reservation', label: 'Plate 01' }),
        hold({ held_as: 'reservation', label: 'Rear sleeve' }),
      ],
    }).page;

    expect(emptyWeightNote(planned, leaves('138', { short_g: '12' }))).toEqual({
      kind: 'warn',
      title: '138 g left, 12 g short for your plan',
      text: 'Plate 01 and Rear sleeve need 150 g together.',
    });
  });

  it('gives only bounds, and no sum of the plates, for a shortage during a print', () => {
    const printing = page({}, { held_as: 'reservation' });
    const after = leaves('18', {
      ...DURING_A_PRINT,
      reserved_g: '174',
      short_g: '9',
      short_is_at_least: true,
    });

    expect(emptyWeightNote(printing, after)).toEqual({
      kind: 'warn',
      title: 'At most 18 g left, at least 9 g short for your plan',
      text: '',
    });
  });

  it('never says that the plan fits an amount that is only a bound', () => {
    const uncounted = leaves('192', { certainty: 'at_most', is_upper_bound: true });

    expect(emptyWeightNote(page(), uncounted)).toBeNull();
    expect(stillFitsSentence(page(), '192', uncounted)).toBeNull();
    expect(planAfterMoveText(page(), uncounted)).toBeNull();
  });
});
