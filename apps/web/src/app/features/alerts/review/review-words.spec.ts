import type { InboxDetail } from '../data/alert-types';
import { answerOf, foundBy, looksFineText, printerReport, seenItTooText } from './review-words';

const running = { state: 'printing', ended_after: null, ended_by: null } as const;

describe('the words of a review', () => {
  it('reads the answer from the status', () => {
    expect(answerOf({ status: 'saw_it_too' })).toBe('confirmed');
    expect(answerOf({ status: 'looks_fine' })).toBe('dismissed');
    expect(answerOf({ status: 'to_look_at' })).toBeNull();
  });

  it('makes no promise about pictures that are gone', () => {
    expect(seenItTooText({ print_of_alert: running, pictures: [] })).toBe(
      'It doesn’t change the result of the print.',
    );
  });

  it('names what stays quiet', () => {
    expect(looksFineText({ problem: 'loose_strands' })).toContain('loose strands');
  });

  it('gives an old status its time', () => {
    const printer = {
      state: 'printing',
      percent: 48,
      reported_at: '2026-01-15T17:31:00Z',
      is_fresh: false,
    };

    expect(printerReport({ printer })).toBe('Unknown. Last known at 18:31: printing, 48 %');
    expect(printerReport({ printer: { ...printer, is_fresh: true } })).toBe('Printing, 48 %');
    expect(printerReport({ printer: null })).toBe('Unknown');
  });

  it('never names a real detector for the recording', () => {
    expect(foundBy('recording')).toContain('not a real detection');
    expect(foundBy(null)).toBeNull();
  });
});
