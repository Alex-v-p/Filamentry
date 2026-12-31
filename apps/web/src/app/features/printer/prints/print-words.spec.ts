import { AttemptView, PrintRow, dayText, goodParts, rowResult, rowUsed } from './print-words';

const ROW = {
  result: null,
  good: null,
  copies: null,
  does_not_fit: false,
  needs_you: true,
  used_g: '21.540',
  used_is_minimum: false,
} as PrintRow;

describe('the words of a list of prints', () => {
  it('never shows the grams of a print without a result', () => {
    expect(rowUsed(ROW)).toBe('Unknown');
    expect(rowResult(ROW).words).toBe('Needs you');
  });

  it('shows confirmed grams, as a minimum when a part is open', () => {
    const confirmed = { ...ROW, needs_you: false, result: 'good' } as PrintRow;

    expect(rowUsed(confirmed)).toBe('21.54 g');
    expect(rowUsed({ ...confirmed, used_is_minimum: true })).toBe('At least 21.54 g');
    expect(rowUsed({ ...confirmed, used_g: null })).toBe('Unknown');
  });

  it('says how many parts are good', () => {
    const partly = { ...ROW, result: 'partly_good', good: 1, copies: 2 } as PrintRow;

    expect(rowResult(partly).words).toBe('Partly good, 1 of 2');
  });

  it('shows a weekday this year and includes the year on older dates', () => {
    const now = Date.parse('2026-12-28T20:00:00Z');

    expect(dayText('2026-01-15T17:36:00Z', now)).toBe('Thu 15 Jan');
    expect(dayText('2025-01-15T17:36:00Z', now)).toBe('15 Jan 2025');
    expect(dayText(null, now)).toBe('Unknown');
  });

  it('counts no good pieces while one part is unknown', () => {
    const contents = [
      { good: 2, copies: 2 },
      { good: null, copies: 2 },
    ] as AttemptView['contents'];

    expect(goodParts(contents)).toEqual({ good: null, copies: 4 });
  });
});
