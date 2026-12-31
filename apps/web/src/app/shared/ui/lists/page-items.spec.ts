import { filterSummary } from './filter-summary';
import { pageItems } from './page-items';

describe('pageItems', () => {
  it('shows all of up to 7 pages', () => {
    expect(pageItems(3, 7)).toEqual([1, 2, 3, 4, 5, 6, 7]);
  });

  it('shows first, last, current and one on each side of more', () => {
    expect(pageItems(2, 9)).toEqual([1, 2, 3, null, 9]);
    expect(pageItems(5, 9)).toEqual([1, null, 4, 5, 6, null, 9]);
  });
});

describe('filterSummary', () => {
  it('names up to two values and counts from three', () => {
    expect(filterSummary('Material', ['PETG', 'PLA'])).toBe('PETG, PLA');
    expect(filterSummary('Material', ['PETG', 'PLA', 'TPU'])).toBe('Material, 3');
  });
});
