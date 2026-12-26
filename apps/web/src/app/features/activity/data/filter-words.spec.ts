import type { ActivityView } from './activity-address';
import { anyOf, chipValues, entriesWord, filterTail } from './filter-words';

const NONE: ActivityView = {
  q: '',
  when: '',
  from: '',
  to: '',
  who: [],
  about: [],
  result: [],
  item: '',
};

const TODAY = '2026-01-15';

const line = (count: number, changes: Partial<ActivityView>, itemName = '') =>
  entriesWord(count) + filterTail({ ...NONE, ...changes }, itemName, TODAY);

describe('the line above the results', () => {
  it('names search, result, who, about and date in that order', () => {
    const view: Partial<ActivityView> = {
      q: 'white',
      result: ['failed', 'cancelled'],
      who: ['owner'],
      about: ['filament'],
      when: '7d',
    };

    expect(line(3, view)).toBe(
      '3 entries with “white”, failed or cancelled, by you, about filament, in the last 7 days',
    );
  });

  it.each([
    [
      { q: 'bracket', result: ['failed'], when: '7d' },
      '1 entry with “bracket”, failed, in the last 7 days',
    ],
    [{ when: 'today' }, '1 entry, today'],
    [{ when: '30d' }, '1 entry, in the last 30 days'],
    [{ from: '2026-01-09', to: '2026-01-15' }, '1 entry, from 9 to 15 Jan'],
    [{ from: '2026-01-09', to: '2026-01-09' }, '1 entry, on 9 Jan'],
    [{ who: ['owner', 'ai'] }, '1 entry, by you or AI'],
    [{ about: ['settings'] }, '1 entry, about settings and sign-in'],
  ] as const)('writes %o', (view, expected) => {
    expect(line(1, view as Partial<ActivityView>)).toBe(expected);
  });

  it('names the one thing whose history is shown', () => {
    expect(line(3, { item: 'white' }, 'White W-02')).toBe('3 entries about White W-02');
  });

  it('leaves out a search of one character, which is not sent', () => {
    expect(line(2, { q: 'w' })).toBe('2 entries');
  });

  it('joins choices and counts them on a chip from three', () => {
    expect(anyOf(['failed', 'cancelled', 'undone'])).toBe('failed, cancelled or undone');
    expect(chipValues(['You', 'AI'])).toEqual(['You', 'AI']);
    expect(chipValues(['You', 'AI', 'Printer'])).toEqual(['3 chosen']);
  });
});
