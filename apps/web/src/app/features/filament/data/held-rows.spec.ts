import { SpoolRow, heldRows } from './held-rows';

const row = (id: string, grams = '100') =>
  ({ spool: { id }, amount: { net_g: grams } }) as unknown as SpoolRow;

const ids = (rows: SpoolRow[]) => rows.map((one) => one.spool.id);

describe('heldRows', () => {
  it('keeps the order on screen when a refresh sorts otherwise', () => {
    expect(ids(heldRows(['a', 'b'], [row('b'), row('a')], []))).toEqual(['a', 'b']);
  });

  it('puts a new spool where the server has it', () => {
    expect(ids(heldRows(['a', 'c'], [row('a'), row('b'), row('c')], []))).toEqual(['a', 'b', 'c']);
  });

  it('keeps a spool that stopped matching the filter, with its new figures', () => {
    const rows = heldRows(['a', 'b'], [row('b')], [row('a', '80'), row('b')]);

    expect(ids(rows)).toEqual(['a', 'b']);
    expect(rows[0].amount.net_g).toBe('80');
  });

  it('takes away a spool that is not in use any more', () => {
    expect(ids(heldRows(['a', 'b'], [row('b')], []))).toEqual(['b']);
  });
});
