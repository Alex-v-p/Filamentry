import type { InboxDetail } from '../data/alert-types';
import {
  answerOf,
  endedAction,
  foundBy,
  looksFineText,
  printerReport,
  resultLine,
  seenItTooText,
} from './review-words';

const running = { state: 'running', ended_after: null, ended_by: null } as const;

describe('the words of a review', () => {
  it('reads the answer also when the status says something else', () => {
    expect(answerOf({ answer: 'confirmed' })).toBe('confirmed');
    expect(answerOf({ answer: null })).toBeNull();
  });

  it('says that a result is noted once it is', () => {
    const noted = resultLine({ print_of_alert: running, result_noted: 'failed' });

    expect(noted).toContain('You noted this print as failed');
    expect(resultLine({ print_of_alert: running, result_noted: null })).toContain('stays open');
  });

  it.each([
    ['failed', 'note_result'],
    ['succeeded', 'note_result'],
    ['cancelled', 'enter_filament'],
    ['ended_unknown', 'say_how_it_went'],
  ] as const)('offers the result of a print that %s', (state, action) => {
    const print = { state, ended_after: null, ended_by: '2026-01-15T17:36:00Z' };

    expect(endedAction({ print_of_alert: print, result_noted: null })).toBe(action);
    expect(endedAction({ print_of_alert: print, result_noted: 'failed' })).toBe('show_print');
    expect(endedAction({ print_of_alert: running, result_noted: null })).toBeNull();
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
