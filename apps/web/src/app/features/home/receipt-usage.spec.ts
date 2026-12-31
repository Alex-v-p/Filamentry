import { makeQuickFixtures } from '../../core/api/quick-fixtures';
import { receiptUsage } from './receipt-usage';

describe('the saved print summary', () => {
  const { print } = makeQuickFixtures();
  const [estimate] = print.usage_lines;

  it('distinguishes known, estimated and unknown amounts', () => {
    expect(receiptUsage(print)).toBe('≈24 g used');
    expect(receiptUsage({ ...print, usage_lines: [{ ...estimate, grams: null }] })).toBe(
      'Filament used unknown',
    );
    expect(receiptUsage({ ...print, usage_lines: [] })).toBe('Filament used unknown');
    expect(
      receiptUsage({
        ...print,
        usage_lines: [{ ...estimate, grams: '12.345', provenance: 'manual' }],
      }),
    ).toBe('12.345 g used');
  });

  it('keeps an unknown portion visible beside a known estimate', () => {
    expect(receiptUsage({ ...print, usage_lines: [estimate, { ...estimate, grams: null }] })).toBe(
      '≈24 g recorded · total unknown',
    );
  });
});
