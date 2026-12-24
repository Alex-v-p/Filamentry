import { amount, weighing } from '../text/test-amounts';
import { list, row } from '../page/test-list';
import { EMPTY_VIEW, serverView } from './list-address';
import type { ListView } from './list-address';
import { LoadedList, localList } from './local-list';

const free = (id: string, label: string, grams: string | null) =>
  row(id, label, { amount: amount({ free_g: grams }), last_weighing: weighing() });

const ROWS = [free('1', 'Black C', '20'), free('2', 'Black B', null), free('3', 'Black A', '90')];

function loaded(view: Partial<ListView> = {}, items = ROWS): LoadedList {
  return {
    question: serverView({ ...EMPTY_VIEW, ...view }),
    list: list({ items, total: items.length }),
  };
}

function labels(wanted: Partial<ListView>, from: LoadedList[]): string[] | null {
  const answer = localList({ ...EMPTY_VIEW, ...wanted }, from);

  return answer && answer.items.map((one) => one.spool.label);
}

describe('the list out of the loaded rows', () => {
  it('sorts by free grams with the unknown ones last', () => {
    expect(labels({ sort: 'free' }, [loaded()])).toEqual(['Black A', 'Black C', 'Black B']);
  });

  it('finds a short code written without its line', () => {
    expect(labels({ q: 'b01', sort: 'name' }, [loaded()])).toEqual(['Black C']);
  });

  it('takes the order that only the server knows from an answer it gave', () => {
    const added = loaded({ sort: 'added' }, [ROWS[1], ROWS[0], ROWS[2]]);

    expect(labels({ sort: 'added' }, [added, loaded()])).toEqual(['Black B', 'Black C', 'Black A']);
    expect(labels({ sort: 'added' }, [loaded()])).toBeNull();
  });

  it('has no answer for a filter that was never loaded', () => {
    expect(labels({ needs: true }, [loaded()])).toBeNull();
  });
});
