import { WeighedFacts, beforePrintText, lastWeighedText, phoneRowStateText } from './state-text';
import { weighing } from './test-amounts';

const TIME = { nowMs: Date.parse('2026-01-15T17:16:00Z'), fullDates: false };

function facts(changes: Partial<WeighedFacts> = {}): WeighedFacts {
  return {
    certainty: 'measured',
    lastWeighing: weighing(),
    isBeforeRunningPrint: false,
    ...changes,
  };
}

describe('Last weighed (list)', () => {
  it('has the state word with the age under it', () => {
    expect(lastWeighedText(facts(), TIME)).toEqual({
      word: 'Measured',
      detail: '2 days ago',
      beforeRunningPrint: null,
    });
  });

  it.each([
    [
      'at_most',
      { measured_at: '2026-01-15T08:00:00Z', during_print: true },
      'Weighed today, during a print',
    ],
    ['rough', { measured_at: '2026-01-15T08:00:00Z', gross_g: null }, 'Entered today'],
    ['rough', { measured_at: '2026-01-15T08:00:00Z', tare_is_guess: true }, 'Weighed today'],
    [
      'unknown',
      { measured_at: '2026-01-15T08:00:00Z', empty_weight_missing: true },
      'Weighed today, empty weight missing',
    ],
  ] as const)('tells how a %s amount was last weighed', (certainty, changes, expected) => {
    const text = lastWeighedText(facts({ certainty, lastWeighing: weighing(changes) }), TIME);

    expect(text.detail).toBe(expected);
  });

  it('says "Weigh again" for at most', () => {
    expect(lastWeighedText(facts({ certainty: 'at_most' }), TIME).word).toBe('Weigh again');
  });

  it('says "Never weighed" without a weighing', () => {
    const never = facts({ certainty: 'unknown', lastWeighing: null });

    expect(lastWeighedText(never, TIME)).toMatchObject({
      word: 'Unknown',
      detail: 'Never weighed',
    });
  });

  it('adds that it was weighed before the running print, with the time when offline', () => {
    const before = facts({ isBeforeRunningPrint: true });
    const offlineSince = Date.parse('2026-01-15T17:16:00Z');

    expect(lastWeighedText(before, TIME).beforeRunningPrint).toBe('before this print');
    expect(lastWeighedText(before, { ...TIME, offlineSince }).beforeRunningPrint).toBe(
      'before the print running at 18:16',
    );
  });

  it('writes the date of a sample spool while another printer is followed', () => {
    const text = lastWeighedText(facts(), { ...TIME, fullDates: true });

    expect(text.detail).toBe('Tue 13 Jan 2026, 13:00');
  });
});

describe('Phone row', () => {
  it('leaves out the word "Unknown"', () => {
    const never = facts({ certainty: 'unknown', lastWeighing: null });

    expect(phoneRowStateText(never, TIME)).toMatchObject({ word: null, detail: 'Never weighed' });
    expect(phoneRowStateText(facts(), TIME).word).toBe('Measured');
  });
});

describe('Slot card', () => {
  it('says "Before the print running now"', () => {
    expect(beforePrintText('slot')).toBe('Before the print running now');
  });
});
