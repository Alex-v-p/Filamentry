import { amount, weighing } from '../text/test-amounts';
import type { HistoryLine } from './history-words';
import { noteOfSpool } from './note-of-spool';
import { hold, spoolData } from './test-spool';

const NOW = Date.parse('2026-01-15T12:00:00Z');

function note(...args: Parameters<typeof spoolData>) {
  return noteOfSpool(spoolData(...args), NOW);
}

describe('the one note of a spool', () => {
  it('is absent for a measured spool and for an unknown amount', () => {
    expect(note({})).toBeNull();
    expect(note({ amount: amount({ certainty: 'unknown', net_g: null }) })).toBeNull();
  });

  it('puts probably empty before being short for the plan', () => {
    const empty = amount({ certainty: 'probably_empty', net_g: '-2', short_g: '158' });

    expect(note({ amount: empty })?.title).toBe('Probably empty');
    expect(note({ amount: empty })?.text).toContain('2 g below nothing');
  });

  it('tells the reasons for "at most" apart', () => {
    const atMost = amount({ certainty: 'at_most', net_g: '188' });
    const reserved = { ...atMost, free_unknown_until: 'print_ends' as const };
    const text = (changes: Parameters<typeof spoolData>[0]) => note(changes)!.text;

    expect(text({ amount: atMost, holds: [hold({ phase: 'grams_unknown' })] })).toContain(
      'enter the grams',
    );
    expect(text({ amount: atMost, holds: [hold({ held_as: 'unsplit_total' })] })).toContain(
      'how much came off',
    );
    expect(text({ amount: reserved })).toContain('again after the print');
    expect(text({ amount: atMost })).toContain('new plates can’t use it yet');
  });

  // After "I'm not sure" the print holds the spool too.
  it('says that a weighing isn’t counted when the server names that as the reason', () => {
    const atMost = amount({
      certainty: 'at_most',
      net_g: '192',
      uncounted_weighing_is_reason: true,
    });
    const data = { amount: atMost, holds: [hold({ phase: 'running' })] };

    expect(note(data)?.text).toContain('if the print had started');

    const unsure = { not_counted: 'order_unknown', during_attempt_id: 'print-1' } as HistoryLine;
    const named = spoolData({ ...data, holds: [hold({ print_id: 'print-1', label: 'Bracket' })] });

    expect(noteOfSpool(named, NOW, false, [unsure])?.text).toContain('if Bracket had started');
    const unlinked = { ...unsure, during_attempt_id: null };
    expect(noteOfSpool(named, NOW, false, [unlinked])?.text).toBe(
      'Your last weighing isn’t counted because its timing is uncertain.',
    );
  });

  it('draws only a shortage, at most, empty and old readings as warnings', () => {
    const rough = note({ amount: amount({ certainty: 'rough' }) });
    const short = note({ amount: amount({ reserved_g: '200', short_g: '8' }) });
    const ended = note({ holds: [hold({ phase: 'ended', print_id: 'print-1' })] });

    expect([rough?.kind, short?.kind, ended?.kind]).toEqual(['info', 'warn', 'info']);
  });

  it('dates an old reading of a sample spool instead of counting days', () => {
    const data = spoolData({
      amount: amount({ certainty: 'old_reading' }),
      last_weighing: weighing(),
    });

    expect(noteOfSpool(data, NOW, true)?.title).toContain('13 Jan 2026');
  });

  it('names the plate that is short, without a button for the planner', () => {
    const short = note({
      amount: amount({ reserved_g: '150', short_g: '12' }),
      holds: [hold({ held_as: 'reservation', label: 'Front hood' })],
    });

    expect(short).toMatchObject({
      title: '12 g short for your plan',
      action: { kind: 'new_plan' },
    });
    expect(short?.text).toBe('Front hood needs 150 g on this spool.');
  });

  it('asks to confirm a guessed empty weight', () => {
    const rough = note({
      amount: amount({ certainty: 'rough' }),
      last_weighing: weighing({ tare_is_guess: true }),
    });

    expect(rough?.action).toEqual({ kind: 'empty_weight' });
  });

  it('puts an old reading before a print that isn’t confirmed', () => {
    const ended = hold({ phase: 'ended', print_id: 'print-1' });
    const old = note({
      amount: amount({ certainty: 'old_reading' }),
      last_weighing: weighing(),
      holds: [ended],
    });

    expect(old?.title).toBe('Weighed 2 days ago');
    expect(note({ holds: [ended] })?.action).toEqual({ kind: 'confirm', attemptId: 'print-1' });
  });
});
