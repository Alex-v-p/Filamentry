import { signal } from '@angular/core';
import { of, throwError } from 'rxjs';

import { runBulk } from './run-bulk';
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

  it('keeps what failed selected, and ends when nothing did', async () => {
    const selection = createSelection();

    selection.start();
    selection.setPage(PAGE, true);

    const result = await runBulk(selection.ids(), (id) =>
      id === 'b' ? throwError(() => new Error('changed')) : of(null),
    );

    selection.finishAction(result.failed.map((failure) => failure.id));

    expect(result.done).toEqual(['a', 'c', 'd']);
    expect([...selection.ids()]).toEqual(['b']);
    expect(selection.selecting()).toBe(true);

    selection.finishAction([]);
    expect(selection.selecting()).toBe(false);
  });
});
