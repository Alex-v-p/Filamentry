import { amount } from '../text/test-amounts';
import { spoolData } from '../spool/test-spool';
import { CorrectionValues, WeighPreview, buttonText, effectText } from './correction';

function values(changes: Partial<CorrectionValues>): CorrectionValues {
  return {
    kind: 'correction',
    grams: '180',
    note: '',
    when: null,
    answeredPrint: null,
    ...changes,
  };
}

const page = spoolData({ amount: amount({ net_g: '192', reserved_g: '162' }) }).page;

describe('correcting an amount', () => {
  it('says on the button what happens', () => {
    expect(buttonText(values({}))).toBe('Set to 180 g');
    expect(buttonText(values({ kind: 'disposal', grams: '5' }))).toBe('Take off 5 g');
    expect(buttonText(values({ kind: 'receipt', grams: '5' }))).toBe('Add 5 g');
    expect(buttonText(values({ when: 'not_sure' }))).toBe('Save, not counted');
  });

  // The answer stays behind for a moment after the kind is switched.
  it('ignores an answer for a kind that doesn’t ask', () => {
    const switched = values({ kind: 'disposal', when: 'not_sure' });

    expect(buttonText(switched)).toBe('Take off 180 g');
  });

  it('says what is left and whether the plan still fits', () => {
    const adjustment = {
      before: amount({ net_g: '192', reserved_g: '162' }),
      after: amount({ net_g: '187', reserved_g: '162' }),
      plan: null,
    };
    const disposal = values({ kind: 'disposal', grams: '5' });
    const text = effectText(disposal, page, undefined, adjustment);

    expect(text).toBe('Black A goes from 192 g to 187 g. Your plan needs 162 g and still fits.');
  });

  it('judges the plan by what counts after a new amount', () => {
    const preview = {
      before: amount({ net_g: '192' }),
      after: amount({ net_g: '180', reserved_g: '162', free_unknown_until: 'print_ends' }),
    } as WeighPreview;

    expect(effectText(values({}), page, preview)).toBe('Black A goes from 192 g to 180 g.');
  });
});
