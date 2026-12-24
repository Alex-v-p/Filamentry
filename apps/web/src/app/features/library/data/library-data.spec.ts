import { catalogueQuery, filtersFromSaved } from './library-query';
import { model, question, standing } from './library-testing';
import { searchCopy } from './offline-search';

describe('catalogueQuery', () => {
  it('takes the open list as a filter of its own', () => {
    const query = catalogueQuery(
      question({ collection: ['other'] }, { place: { kind: 'collection', id: 'open' } }),
    );

    expect(query.collection_ids).toEqual(['open']);
  });

  it('keeps the order of "Recently opened" whatever was chosen', () => {
    const query = catalogueQuery(
      question({}, { place: { kind: 'recent' }, order: { order: 'name', reversed: true } }),
    );

    expect([query.recent_only, query.sort, query.reverse]).toEqual([true, 'recent', false]);
  });

  it('writes a saved search back as the address has it', () => {
    const restored = filtersFromSaved({
      sort: 'name',
      reverse: true,
      without_collection: true,
      collection_ids: ['one'],
    } as never);

    expect([restored.sort, restored.collection]).toEqual(['-name', ['one', 'none']]);
  });
});

describe('searchCopy', () => {
  const comb = model({ id: 'comb', name: 'Cable comb', tags: ['Café'], favourite: true });
  const hook = model({
    id: 'hook',
    name: 'Headphone hook 10',
    last_opened_at: '2026-01-10T10:00:00Z',
    size_mm: null,
  });
  const two = model({ id: 'two', name: 'Headphone hook 2', standing: standing() });
  const ids = (found: { id: string }[]) => found.map((one) => one.id);
  const search = (...args: Parameters<typeof question>) =>
    ids(searchCopy([comb, hook, two], question(...args), {}));

  it('finds words in names and tags, without accents or capitals', () => {
    expect(search({ q: 'CAFE cable' })).toEqual(['comb']);
  });

  it('narrows with the filters that the device can answer', () => {
    expect(search({ fav: true })).toEqual(['comb']);
    expect(search({ size: ['unknown'] })).toEqual(['hook']);
  });

  it('sorts names in Dutch order with numbers by value', () => {
    const byName = search({}, { order: { order: 'name', reversed: false } });

    expect(byName).toEqual(['comb', 'two', 'hook']);
  });

  it('keeps what was never opened last, also turned round', () => {
    const turned = search({}, { order: { order: 'recent', reversed: true } });

    expect(turned[0]).toBe('hook');
  });

  it.each([
    ['what fits', { fits: 'free' as const }],
    ['only spools in the printer', { loaded: true }],
    ['a weight limit', { maxg: '50' }],
    ['the estimate', { estimate: ['none' as const] }],
  ])('lists nothing for %s, which only the server knows', (_case, filters) => {
    expect(search(filters)).toEqual([]);
  });

  it('sorts by the grams kept last, with unknown ones last both ways', () => {
    const grams = { hook: '4.50', two: '12.00' };
    const least = (reversed: boolean) =>
      ids(
        searchCopy(
          [comb, hook, two],
          question({}, { order: { order: 'least_filament', reversed } }),
          {},
          grams,
        ),
      );

    expect(least(false)).toEqual(['hook', 'two', 'comb']);
    expect(least(true)).toEqual(['two', 'hook', 'comb']);
  });
});
