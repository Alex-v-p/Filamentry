import { amount } from '../text/test-amounts';
import { hold, spoolData } from '../spool/test-spool';
import { emptyWeightNote, stillFitsSentence } from './plan-words';

function page(
  changes: Parameters<typeof amount>[0] = {},
  running: Parameters<typeof hold>[0] | null = null,
) {
  const holds = running ? [hold({ phase: 'running', label: 'Two-tone label', ...running })] : [];

  return spoolData({ amount: amount({ reserved_g: '150', ...changes }), holds }).page;
}

/** What the server says a new empty weight leaves. */
function leaves(net_g: string, short_g = '0') {
  return { net_g, short_g, free_unknown_until: null };
}

describe('what a new amount means for the plan', () => {
  it('never says plainly that it fits when colour-change waste is missing', () => {
    const missing = page({ reserved_misses_waste: true });

    expect(stillFitsSentence(missing, '192')).toContain('without colour-change waste');
    expect(emptyWeightNote(missing, leaves('192'))).toMatchObject({
      kind: 'info',
      title: 'Still fits, without colour-change waste.',
    });
  });

  it('says nothing while a print that was weighed halfway leaves it open', () => {
    const open = page({ free_unknown_until: 'print_ends' });

    expect(stillFitsSentence(open, '192')).toBeNull();
    expect(emptyWeightNote(open, { ...leaves('90'), free_unknown_until: 'print_ends' })).toBeNull();
  });

  it('names the running print only when it has no estimate', () => {
    const without = page({}, { held_as: 'whole_spool' });
    const reserved = page({}, { held_as: 'reservation' });

    expect(stillFitsSentence(without, '192')).toContain('but Two-tone label is using Black A');
    expect(stillFitsSentence(reserved, '192')).toBe('Your plan needs 150 g and still fits.');
    expect(emptyWeightNote(reserved, leaves('192'))?.text).toBe('It needs 150 g.');
  });

  it('warns how short the new empty weight makes the plan', () => {
    expect(emptyWeightNote(page(), leaves('138', '12'))).toMatchObject({
      kind: 'warn',
      title: '138 g left, 12 g short for your plan',
    });
  });
});
