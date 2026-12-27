import {
  AttemptView,
  PrintRow,
  dayText,
  endedText,
  goodParts,
  rowResult,
  rowUsed,
} from './print-words';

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

  it('says "before" for an end that nobody saw', () => {
    const end = { ended_by: '2026-01-15T17:36:00Z', earliest_at: null, is_seen: false };

    expect(endedText(end)).toBe('Before Thu 18:36');
    expect(endedText({ ...end, ended_by: null })).toBe('Unknown');
    expect(dayText(end.ended_by)).toBe('Thu 15 Jan');
  });

  it('counts no good pieces while one part is unknown', () => {
    const contents = [
      { good: 2, copies: 2 },
      { good: null, copies: 2 },
    ] as AttemptView['contents'];

    expect(goodParts(contents)).toEqual({ good: null, copies: 4 });
  });
});
