import { HistoryLine, lineWords, undoableEmptyWeightLine } from './history-words';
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
    stated_g: null,
    corrects_amount: false,
    undo_event_id: null,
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

  it('says from which spool a moved print came, also when its grams are unknown', () => {
    const moved = line({
      kind: 'print_moved',
      attempt_id: 'print-1',
      print_label: 'Bracket',
      other_spool: { id: 'spool-2', label: 'Black A' },
    } as Partial<HistoryLine>);
    const what = (change_g: string | null) => lineWords({ ...moved, change_g }, []).what;

    expect(what(null)).toContain('moved from Black A');
    expect(what('-5')).toContain('moved from Black A');
    expect(what('5')).toContain('moved to Black A');
    expect(what('0')).toContain('moved to Black A');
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

  it('never shows the old balance as the typed amount of a weighing that isn’t counted', () => {
    const typed = line({ kind: 'weighed_not_counted', gross_g: null, tare_g: null });
    const words = lineWords({ ...typed, not_counted: 'order_unknown' }, []);

    expect(words.what).not.toContain('192');
    expect(words.what).not.toContain('Weighed');
    expect(words.how).toBe('Not counted');
  });

  it('explains uncertain timing without claiming there was a print', () => {
    const raw = line({ kind: 'weighed_not_counted', not_counted: 'order_unknown' });
    expect(lineWords(raw, [])).toMatchObject({
      under: ['Timing uncertain. Stock unchanged.'],
      change: 'No change',
      how: 'Not counted',
    });
  });

  it('says what a weighing was before the empty weight changed', () => {
    const words = lineWords(line({ previous_net_g: '197' }), []);

    expect(words.under).toContain('was 197 g');
  });

  it.each(['weighed_not_counted', 'empty_weight_changed'] as const)(
    'marks %s as undone',
    (kind) => {
      const words = lineWords(line({ kind, not_counted: 'undone', previous_tare_g: '200' }), []);

      expect(words.how).toBe('Undone');
    },
  );

  it('offers to undo only an empty weight that nothing was saved after', () => {
    const changed = line({
      id: 'changed',
      kind: 'empty_weight_changed',
      undo_event_id: 'event',
    });
    const running = line({ id: 'running', kind: 'print_open' });

    expect(undoableEmptyWeightLine([running, changed, line({})])).toBe('changed');
    expect(undoableEmptyWeightLine([line({}), changed])).toBeNull();
    expect(undoableEmptyWeightLine([{ ...changed, undo_event_id: null }])).toBeNull();
  });

  it('names the typed grams of a weighing that isn’t counted', () => {
    const typed = { kind: 'weighed_not_counted', gross_g: null, stated_g: '150' } as const;

    expect(lineWords(line(typed), []).what).toBe('Rough amount, 150 g');
    expect(lineWords(line({ ...typed, corrects_amount: true }), []).what).toBe(
      'The number was wrong, 150 g',
    );
  });

  it('puts the note under the line', () => {
    const words = lineWords(line({ kind: 'threw_away', note: 'Tangled end' }), []);

    expect(words.under).toEqual(['“Tangled end”']);
  });
});
