import type { Entry, UndoState } from './activity-types';
import { entry, undo } from './test-entries';
import { asPlainText, rowReason, undoneAtText } from './undo-reasons';

const TODAY = '2026-01-15';

const white: Entry['items'] = [
  {
    kind: 'spool',
    id: 'white',
    name: 'White',
    code: 'W-02',
    facts: {},
    sentence: [],
    detail: [],
    is_gone: false,
    corrected_by_event_id: null,
  },
];

const reasonOf = (changes: Partial<UndoState>, today = TODAY) =>
  rowReason(entry({ items: white, undo: undo({ availability: 'impossible', ...changes }) }), today);

const textOf = (changes: Partial<UndoState>, today = TODAY) => {
  const reason = reasonOf(changes, today);

  return reason && asPlainText(reason);
};

describe('why an entry can’t be undone', () => {
  it.each([
    ['sample_entry', 'Can’t be undone: this is a sample entry.'],
    ['pictures_deleted', 'Can’t be undone: the pictures are gone.'],
    ['pictures_would_go', 'Can’t be undone: it would delete pictures of alerts.'],
    ['demo_removed', 'Can’t be undone: the demo data was removed.'],
    ['mute_ended', 'Can’t be undone: this mute has already ended.'],
    ['mute_end_passed', 'Can’t be undone: the time it was muted for has passed.'],
    [
      'print_already_ended',
      'Can’t be undone: it was muted until a print ended, and that print isn’t running any more.',
    ],
    [
      'print_not_running',
      'Can’t be undone: it was muted until a print ended, and that print isn’t running any more.',
    ],
    ['something_new', 'Can’t be undone.'],
  ])('has words for %s', (reason, words) => {
    expect(textOf({ reason })).toBe(words);
  });

  it('names the spool and the time of its newer weight', () => {
    const newer = {
      reason: 'newer_weighing',
      by_occurred_at: '2026-01-15T19:00:00Z',
      by_measured_at: '2026-01-15T17:15:00Z',
    };

    expect(textOf(newer)).toBe('Can’t be undone: White has a newer weight from 18:15.');
    expect(textOf(newer, '2026-01-16')).toBe(
      'Can’t be undone: White has a newer weight from 15 Jan, 18:15.',
    );
    expect(textOf({ ...newer, by_measured_at: null })).toBe(
      'Can’t be undone: White has a newer weight from 20:00.',
    );
    expect(textOf({ reason: 'newer_weighing' })).toBe('Can’t be undone: White has a newer weight.');
  });

  it('leads from the time of a correction to its entry', () => {
    const corrected = {
      reason: 'corrected',
      by_event_id: 'e2',
      by_occurred_at: '2026-01-15T17:05:00Z',
    };

    expect(reasonOf(corrected)).toEqual({
      before: 'Can’t be undone: this was corrected at ',
      link: { words: '18:05', eventId: 'e2' },
      after: '. Undo the correction first.',
    });
    expect(textOf(corrected, '2026-01-16')).toBe(
      'Can’t be undone: this was corrected on 15 Jan at 18:05. Undo the correction first.',
    );
  });

  it('names what was changed again', () => {
    const renamed = {
      reason: 'changed_since',
      by_occurred_at: '2026-01-15T16:55:00Z',
      newer_changes: { name: { from: 'Cable comb', to: 'Comb' } },
    };

    expect(textOf(renamed)).toBe('Can’t be undone: the name was changed again at 17:55.');
    expect(textOf(renamed, '2026-01-16')).toBe(
      'Can’t be undone: the name was changed again on 15 Jan at 17:55.',
    );
  });

  it('says nothing where no undo is offered, or where it still can be', () => {
    expect(textOf({ reason: 'not_offered' })).toBeNull();
    expect(rowReason(entry(), TODAY)).toBeNull();
  });

  it('gives the day of an undo that isn’t of today', () => {
    expect(undoneAtText('2026-01-15T17:02:00Z', TODAY)).toBe('Undone at 18:02');
    expect(undoneAtText('2026-01-14T17:02:00Z', TODAY)).toBe('Undone on 14 Jan at 18:02');
    expect(undoneAtText('2026-12-27T23:02:00Z', '2026-12-29')).toBe('Undone on 28 Dec at 00:02');
    expect(undoneAtText('2026-12-27T23:02:00Z', '2027-01-01')).toBe(
      'Undone on 28 Dec 2026 at 00:02',
    );
  });
});
