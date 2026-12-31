import { LIBRARY_FILTERS, LibraryFilters } from '../data/library-filters';
import { question } from '../data/library-testing';
import { filterRemoval, reasonPhrase, resultsTitle, withoutFilterText } from './search-words';

const filters = (changes: Partial<LibraryFilters>) => question(changes).filters;

describe('the words of the search results', () => {
  it('moves the marks with the words in front of the matched text', () => {
    const phrase = reasonPhrase({ field: 'tag', text: 'cable', ranges: [{ start: 0, end: 5 }] });
    const [range] = phrase.ranges;

    expect(phrase.text.slice(range.start, range.end)).toBe('cable');
  });

  it('counts the related models only beside one clear match on a computer', () => {
    const outcome = { layout: 'one' as const, corrections: [], matched_fields: [] };

    expect(resultsTitle(outcome, 3, 'sleeve', false)).toBe('1 strong match, 2 related');
    expect(resultsTitle(outcome, 3, 'sleeve', true)).toBe('1 match');
    expect(resultsTitle(outcome, 1, 'sleeve', false)).toBe('1 match');
    expect(resultsTitle(outcome, 0, 'sleeve', false)).toBe('Nothing matches “sleeve”');
  });

  it('removes one of two tags and keeps the other', () => {
    const removal = filterRemoval(
      { filter: 'tag_ids', value: 't1', models: 2 },
      filters({ tag: ['t1', 't2'] }),
      null,
    );

    expect(removal.changes).toEqual({ tag: ['t2'] });
  });

  it('empties every address name of a filter', () => {
    const removal = filterRemoval(
      { filter: 'sizes', value: null, models: 2 },
      filters({ size: ['s'], minmm: '10' }),
      null,
    );

    expect(removal.changes).toEqual({
      size: LIBRARY_FILTERS.size.fallback,
      minmm: '',
      maxmm: '',
    });
  });

  it('only promises a match without the filter when there is one', () => {
    const black = [{ filter: 'colours', value: null, models: 0 }];
    const chosen = filters({ colour: ['Black'] });

    expect(withoutFilterText(black, null, chosen, 2, null)).toContain('2 models match');
    expect(withoutFilterText(black, null, chosen, 0, 'bracket')).toContain('no exact match');
  });
});
