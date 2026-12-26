import {
  EMPTY_VIEW,
  isNarrowed,
  queryFromView,
  serverView,
  shownFromQuery,
  viewFromQuery,
  withoutFilters,
} from './list-address';

describe('the address of the list', () => {
  it('gives back what it wrote, without the defaults', () => {
    const view = { ...EMPTY_VIEW, q: 'b05', material: ['PETG'], free: '10', needs: true };

    expect(queryFromView(EMPTY_VIEW)).toEqual({});
    expect(viewFromQuery(queryFromView(view))).toEqual(view);
  });

  it('falls back for what a hand edit left behind', () => {
    const view = viewFromQuery({ sort: 'colour', free: 'many' });

    expect([view.sort, view.free]).toEqual(['plan', null]);
    expect(shownFromQuery({ shown: '30' })).toBe(48);
    expect(shownFromQuery({ shown: '-4' })).toBe(24);
  });

  it('does not count the used up spools as a filter', () => {
    expect(isNarrowed({ ...EMPTY_VIEW, usedup: true, sort: 'name' })).toBe(false);
    expect(serverView({ ...EMPTY_VIEW, usedup: true }).usedup).toBe('1');
  });

  it('keeps the order and the used up spools when the filters go', () => {
    const view = { ...EMPTY_VIEW, q: 'black', sort: 'free' as const, usedup: true };

    expect(withoutFilters(view)).toEqual({ ...EMPTY_VIEW, sort: 'free', usedup: true });
  });
});
