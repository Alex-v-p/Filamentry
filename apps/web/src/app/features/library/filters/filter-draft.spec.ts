import { question } from '../data/library-testing';
import { appliedFilters } from './applied-filters';
import { FilterDraft } from './filter-draft';

const draftOf = (filters = {}) => new FilterDraft(question(filters).filters);

describe('FilterDraft', () => {
  it.each([
    ['10001', 'Enter at most 10,000 g.'],
    ['12.345', 'Use at most two decimal places for grams.'],
  ])('explains the grams limit for %s without changing the typed value', (maxg, message) => {
    const draft = draftOf({ maxg });

    expect(draft.issues()).toEqual([{ field: 'maxg', message }]);
    expect(draft.filters().maxg).toBe(maxg);
    expect(draft.usable().maxg).toBe('');
  });
  it('asks for grams above 0, and takes a comma for a point', () => {
    const draft = draftOf();

    draft.change({ maxg: '0' });

    expect(draft.issues()).toEqual([{ field: 'maxg', message: 'Enter grams above 0.' }]);

    draft.change({ maxg: '12,50' });

    expect(draft.issues()).toEqual([]);
    expect(draft.usable().maxg).toBe('12.50');
  });

  it('keeps a size that can’t be used on screen instead of dropping it', () => {
    for (const size of ['12.55', 'abc', '0']) {
      const draft = draftOf();

      draft.typeSize('minmm', size);

      expect(draft.issues()).toEqual([
        { field: 'minmm', message: expect.stringContaining('Enter a size') },
      ]);
    }
  });

  it('refuses an "At most" below "At least"', () => {
    const draft = draftOf({ minmm: '120', maxmm: '50' });

    expect(draft.issues()).toEqual([
      { field: 'maxmm', message: expect.stringContaining('smaller') },
    ]);
  });

  it('keeps quick sizes and typed sizes apart', () => {
    const draft = draftOf({ size: ['s'] });

    draft.typeSize('minmm', '20');

    expect(draft.filters().size).toEqual([]);

    draft.toggleSize('m');

    expect(draft.filters().minmm).toBe('');
  });

  it('writes "A revision fits" alone as "Proven fit"', () => {
    const draft = draftOf();

    draft.toggle('fit', 'fits');

    expect(draft.filters()).toMatchObject({ proven: true, fit: [] });

    draft.toggle('fit', 'not_checked');

    expect(draft.filters()).toMatchObject({ proven: false, fit: ['not_checked', 'fits'] });
  });

  it('drops "only in the printer" with the filter it belongs to', () => {
    const draft = draftOf({ fits: 'free', loaded: true });

    draft.setFits(false);

    expect(draft.filters()).toMatchObject({ fits: '', loaded: false });
  });
});

describe('appliedFilters', () => {
  const names = { tag: {}, collection: {} };

  it('keeps the order in which the filters were added', () => {
    const { filters } = question({ material: ['PETG'], colour: ['White'], proven: true });
    const applied = appliedFilters(filters, names, ['colour', 'proven', 'material'], 'all');

    expect(applied.map((filter) => filter.id)).toEqual(['colour', 'proven', 'material']);
  });

  it('doesn’t count the Favourites page as a filter', () => {
    const { filters } = question({ fav: true });

    expect(appliedFilters(filters, names, ['fav'], 'favourites')).toEqual([]);
  });
});
