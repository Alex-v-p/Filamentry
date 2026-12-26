import { dayHeading, everythingText, cannotUndoText, groupLook, shownDays } from './entry-words';
import { entry, group, undo } from './test-entries';

const TODAY = '2026-01-15';

describe('the words around an entry', () => {
  it('heads the days', () => {
    expect(dayHeading('2026-01-15', TODAY)).toBe('Today, Thursday 15 January');
    expect(dayHeading('2026-01-14', TODAY)).toBe('Yesterday, Wednesday 14 January');
    expect(dayHeading('2026-01-13', TODAY)).toBe('Tuesday 13 January');
    expect(dayHeading('2025-12-12', TODAY)).toBe('Friday 12 December 2025');
  });

  it('says which days are on the page and where the history ends', () => {
    expect(shownDays('2026-01-12', '2026-01-15', TODAY)).toBe('Showing 12 to 15 January.');
    expect(everythingText('2025-12-02T10:00:00Z', TODAY)).toBe(
      'That’s everything, back to 2 December 2025.',
    );
  });

  it('gives the reason why an entry can’t be undone', () => {
    const sample = entry({ undo: undo({ availability: 'impossible', reason: 'sample_entry' }) });
    const renamed = entry({
      undo: undo({
        availability: 'impossible',
        reason: 'changed_since',
        by_occurred_at: '2026-01-15T16:55:00Z',
        newer_changes: { name: { from: 'Cable comb', to: 'Comb' } },
      }),
    });

    expect(cannotUndoText(sample)).toBe('Can’t be undone: this is a sample entry.');
    expect(cannotUndoText(renamed)).toBe('Can’t be undone: the name was changed again at 17:55.');
  });

  it('says nothing where no undo is offered', () => {
    const none = entry({ undo: undo({ availability: 'impossible', reason: 'not_offered' }) });

    expect(cannotUndoText(none)).toBeNull();
  });

  it('never gives a group with a failed step the word of the others', () => {
    const mixed = group([entry({ id: 'a' }), entry({ id: 'b', result: 'failed' })]);

    expect(groupLook(mixed)).toBeNull();
    expect(groupLook(group([entry()]))?.words).toBe('Saved');
  });
});
