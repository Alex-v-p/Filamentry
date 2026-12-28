import { CannotRow, StartRow, effectWords, reasonWords } from './start-words';

const when = (value: string | null) => value ?? 'Unknown';

describe('the words of start now', () => {
  it('names the old and the new end of a delayed plan', () => {
    const row = {
      effect: 'delays_plan',
      delays_plan_s: 39_600,
      plan_ends_before_at: 'Mon 09:49',
      plan_ends_now_at: 'Mon 20:49',
    } as StartRow;

    expect(effectWords(row, when)).toEqual({
      lead: 'Delays your plan by 11 h.',
      rest: 'The last print would end Mon 20:49 instead of Mon 09:49.',
    });
  });

  it('says so when nobody can tell how long the delay is', () => {
    const row = { effect: 'delays_plan', delays_plan_s: null } as StartRow;

    expect(effectWords(row, when)).toEqual({
      lead: 'How much this delays your plan is unknown.',
      rest: '',
    });
  });

  it('says nothing about an end that the answer leaves out', () => {
    const row = { effect: 'next_in_plan', plan_ends_now_at: null } as StartRow;

    expect(effectWords(row, when)).toEqual({ lead: 'Next in your plan.', rest: '' });
  });

  it('never writes 0 for grams that nobody knows', () => {
    const row = {
      reason: 'too_little_filament',
      short_g: null,
      spool: null,
    } as CannotRow;

    expect(reasonWords(row, when)).toBe('Too little filament on the spool.');
  });
});
