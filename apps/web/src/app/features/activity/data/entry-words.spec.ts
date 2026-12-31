import { dayHeading, everythingText, groupLook, shownDays } from './entry-words';
import { entry, group } from './test-entries';

const TODAY = '2026-01-15';

describe('the words around an entry', () => {
  it('heads the days', () => {
    expect(dayHeading('2026-01-15', TODAY)).toBe('Today, Thu 15 Jan');
    expect(dayHeading('2026-01-14', TODAY)).toBe('Yesterday, Wed 14 Jan');
    expect(dayHeading('2026-01-13', TODAY)).toBe('Tue 13 Jan');
    expect(dayHeading('2025-12-12', TODAY)).toBe('12 Dec 2025');
  });

  it('says which days are on the page and where the history ends', () => {
    expect(shownDays('2026-01-12', '2026-01-15', TODAY)).toBe('Showing 12 to 15 Jan.');
    expect(everythingText('2025-12-02T10:00:00Z', TODAY)).toBe(
      'That’s everything, back to 2 Dec 2025.',
    );
  });

  it('never gives a group with a failed step the word of the others', () => {
    const mixed = group([entry({ id: 'a' }), entry({ id: 'b', result: 'failed' })]);

    expect(groupLook(mixed)).toBeNull();
    expect(groupLook(group([entry()]))?.words).toBe('Saved');
  });
});
