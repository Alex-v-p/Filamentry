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
  it('finds a model by one of its other names', () => {
    const sleeve = { ...model({ name: 'Split sleeve' }), other_names: ['network cable'] };

    expect(searchCopy([sleeve], question({ q: 'cable' }), {})).toEqual([sleeve]);
  });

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

  it('dates demo prints by the clock of the recording for "Last printed"', () => {
    const printed = (simulated: boolean, id: string) =>
      model({
        id,
        last_print: { finished_at: '2026-01-12T10:00:00Z', simulated } as never,
      });
    const moments = {
      now: Date.parse('2026-12-26T10:00:00Z'),
      demoNow: Date.parse('2026-01-15T10:00:00Z'),
    };
    const models = [printed(true, 'demo'), printed(false, 'own')];

    expect(ids(searchCopy(models, question({ printed: '7' }), {}, {}, moments))).toEqual(['demo']);
  });
});
