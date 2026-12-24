import { HistoryLine, lineWords } from './history-words';
import { hold } from './test-spool';

function line(changes: Partial<HistoryLine>): HistoryLine {
  return {
    id: 'line',
    kind: 'weighed',
    happened_at: '2026-01-13T17:40:00Z',
    change_g: '-2.3',
    left_g: '192',
    left_is_at_most: false,
    used_g: null,
    already_weighed: false,
    gross_g: '392',
    tare_g: '200',
    tare_is_guess: false,
    previous_tare_g: null,
    previous_net_g: null,
    not_counted: null,
    during_attempt_id: null,
    attempt_id: null,
    print_label: null,
    is_estimate: false,
    waste_missing: false,
    note: null,
    ...changes,
  };
}

describe('a line of the history', () => {
  it('words a weighing with its change and what is left', () => {
    expect(lineWords(line({}), [])).toMatchObject({
      what: 'Weighed, 392 g less 200 g empty',
      change: '2.3 g less',
      left: '192 g',
      how: 'Measured',
    });
  });

  it('never writes an unknown change or amount as 0', () => {
    const words = lineWords(line({ kind: 'added', change_g: null, left_g: null }), []);

    expect(words).toMatchObject({ change: 'Unknown', left: 'Unknown' });
  });

  it('writes 0 as no change, and an upper bound as at most', () => {
    const words = lineWords(line({ change_g: '0', left_is_at_most: true }), []);

    expect(words).toMatchObject({ change: 'No change', left: 'At most 192 g' });
  });

  it('keeps an open print unknown and says what stays reserved after it ended', () => {
    const open = line({ kind: 'print_open', attempt_id: 'print-1', print_label: 'Bracket' });
    const ended = lineWords(open, [hold({ print_id: 'print-1', phase: 'ended', grams: '40' })]);
    const running = lineWords(open, [hold({ print_id: 'print-1', phase: 'running' })]);

    expect(ended).toMatchObject({ what: 'Bracket', change: 'Unknown', left: 'Unknown' });
    expect(ended.under).toEqual(['Its 40 g stays reserved until you confirm it']);
    expect(running.what).toBe('Bracket, printing now');
  });

  it('puts the note under the line', () => {
    const words = lineWords(line({ kind: 'threw_away', note: 'Tangled end' }), []);

    expect(words.under).toEqual(['“Tangled end”']);
  });
});
