import { AskedRows, ListRows, mergeRows } from './library-rows';
import { model, question } from './library-testing';
import { catalogueQuery } from './library-query';
import type { CatalogueList, ModelSummary } from './library-types';

const many = (count: number, from = 0) =>
  Array.from({ length: count }, (_, index) => model({ id: `m${from + index}` }));

const asked = (shown = 24): AskedRows => ({
  query: catalogueQuery(question()),
  shown,
  place: 'all',
  visit: 1,
});

const answer = (items: ModelSummary[], total = items.length): CatalogueList => ({
  items,
  total,
  limit: 24,
  offset: 0,
  search: null,
});

const first = (items: ModelSummary[], total = items.length): ListRows =>
  mergeRows(undefined, asked(), answer(items, total), false);

describe('the models that wait behind "Show them"', () => {
  const added = model({ id: 'new' });

  /** 24 of 312 rows, after a refresh that found one model more. */
  const withOneWaiting = () =>
    mergeRows(first(many(24), 312), asked(), answer([added, ...many(23)], 313), false);

  it('counts one on a partly shown list that got a model', () => {
    const rows = withOneWaiting();

    expect([rows.waiting, rows.total, rows.items.length]).toEqual([1, 312, 24]);
  });

  it('counts one when another model went meanwhile', () => {
    const rows = mergeRows(first(many(3)), asked(), answer([added, ...many(2)]), false);

    expect(rows.items.map((item) => item.id)).toEqual(['m0', 'm1']);
    expect([rows.waiting, rows.total]).toEqual([1, 2]);
  });

  it.each([
    ['"Show 24 more"', asked(48), false],
    ['a change of the owner', asked(), true],
  ])('counts none after %s', (_, next, isOwnChange) => {
    const rows = mergeRows(withOneWaiting(), next, answer([added, ...many(47)], 313), isOwnChange);

    expect([rows.waiting, rows.total]).toEqual([0, 313]);
  });
});
