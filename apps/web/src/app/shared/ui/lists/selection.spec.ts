import { signal } from '@angular/core';

import { createSelection } from './selection';

const PAGE = ['a', 'b', 'c', 'd'];

describe('selection', () => {
  it('takes a range with shift', () => {
    const selection = createSelection();

    selection.toggle('a', PAGE);
    selection.toggle('c', PAGE, true);

    expect([...selection.ids()]).toEqual(['a', 'b', 'c']);
  });

  it('keeps the other pages and clears on a change of filters', () => {
    const query = signal('');
    const selection = createSelection({ query });

    selection.setPage(PAGE, true);
    selection.setPage(['e'], true);
    expect(selection.count()).toBe(5);

    query.set('material=PETG');
    expect(selection.count()).toBe(0);
  });

  it('keeps the ticks after an action, except of rows that left', () => {
    const selection = createSelection();

    selection.start();
    selection.setPage(PAGE, true);

    selection.finishAction([]);
    expect(selection.count()).toBe(4);

    selection.finishAction([], PAGE);
    expect(selection.count()).toBe(0);
    expect(selection.selecting()).toBe(true);
  });

  it('keeps only what failed selected', () => {
    const selection = createSelection();

    selection.start();
    selection.setPage(PAGE, true);
    selection.finishAction(['b'], ['a', 'c', 'd']);

    expect([...selection.ids()]).toEqual(['b']);
  });
});
