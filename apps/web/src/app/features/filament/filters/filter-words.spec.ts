import { EMPTY_VIEW } from '../data/list-address';
import { appliedFilters, filterButtonText, showText } from './filter-words';

describe('the words of the filters', () => {
  it('counts each filter once, and not the search or the used up spools', () => {
    const view = { ...EMPTY_VIEW, q: 'b', usedup: true, material: ['PETG', 'PLA'], free: '10' };

    expect(filterButtonText(view)).toBe('Filter (2)');
    expect(appliedFilters(view)[0].without.material).toEqual([]);
  });

  it('says so when only sample spools match', () => {
    const view = { ...EMPTY_VIEW, needs: true };

    expect(showText(view, { matching: 0, matching_samples: 2 })).toBe('Show 2 sample spools');
    expect(showText(view, { matching: 0, matching_samples: 0 })).toBe('Show 0 spools');
    expect(showText(view, undefined)).toBe('Show spools');
  });
});
