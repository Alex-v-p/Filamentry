import { SpoolUse, spoolInUseText } from './spool-in-use';

describe('spoolInUseText', () => {
  it.each<[SpoolUse, string | null, string]>([
    [
      'in_use',
      'the Two-tone label',
      'In use by the Two-tone label. Weigh it after the print, or confirm the print.',
    ],
    [
      'in_use',
      null,
      'In use by a print outside the plan. Weigh it after the print, or confirm the print.',
    ],
    [
      'grams_unknown',
      'the Two-tone label',
      'How much the Two-tone label used is unknown. Weigh it, or enter the grams.',
    ],
    [
      'grams_unknown',
      null,
      'How much a print outside the plan used is unknown. Weigh it, or enter the grams.',
    ],
  ])('says why for %s, %s', (use, print, words) => {
    expect(spoolInUseText(use, print)).toBe(words);
  });
});
