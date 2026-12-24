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
    receivedAt: 0,
  };
}

function labels(wanted: Partial<ListView>, from: LoadedList[]): string[] | null {
  const answer = localList({ ...EMPTY_VIEW, ...wanted }, from);

  return answer && answer.list.items.map((one) => one.spool.label);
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

  it('doesn’t guess how many used up spools a search leaves', () => {
    const from = loaded();

    from.list.used_up_count = 3;

    expect(localList({ ...EMPTY_VIEW, q: 'black' }, [from])!.list.used_up_count).toBeNull();
    expect(localList({ ...EMPTY_VIEW, sort: 'name' }, [from])!.list.used_up_count).toBe(3);
  });

  it('counts the used up spools that match, when their rows were loaded', () => {
    const from = loaded({ usedup: true });
    const usedUp = (id: string, label: string) => ({
      spool: ROWS[0].spool && { ...ROWS[0].spool, id, label, code: null },
      amount: ROWS[0].amount,
      brand: null,
      retired_at: '2026-01-04T12:00:00Z',
    });

    from.list.used_up = [usedUp('8', 'Grey A'), usedUp('9', 'White A')];
    from.list.used_up_count = 2;

    expect(localList({ ...EMPTY_VIEW, q: 'grey' }, [from])!.list.used_up_count).toBe(1);
  });

  it('keeps no sum of free grams, which only the server works out', () => {
    const from = loaded();

    from.list.free_total = {
      material: 'PETG',
      colour_name: 'Black',
      free_g: '110',
      most_on_one_g: '90',
      is_about: false,
      not_counted: [],
    };

    expect(localList({ ...EMPTY_VIEW, sort: 'name' }, [from])!.list.free_total).toBeNull();
  });

  it('filters the rows of an answer without filters as the server does', () => {
    const rows = [
      row('1', 'Black A', { amount: amount({ free_g: '14.90' }), needs_weighing: true }),
      row('2', 'Black B', { amount: amount({ free_g: null }) }),
      row('3', 'Black C', { amount: amount({ free_g: '90', short_g: '5' }) }),
      row('4', 'Black D', { slot: { slot_kind: 'ams', channel: 1 } }),
    ];
    const from = [loaded({}, rows)];
    const found = (wanted: Partial<ListView>) => labels({ sort: 'name', ...wanted }, from);

    expect(found({ material: ['petg'], colour: ['black', 'White'] })).toHaveLength(4);
    expect(found({ material: ['PLA'] })).toEqual([]);
    expect(found({ free: '14' })).toEqual(['Black A', 'Black D']);
    expect(found({ free: '14.5' })).toEqual(['Black D']);
    expect(found({ needs: true })).toEqual(['Black A']);
    expect(found({ loaded: true })).toEqual(['Black D']);
  });

  it('leaves used up spools out of the filters that they never pass', () => {
    const from = loaded();

    from.list.used_up_count = 3;

    expect(localList({ ...EMPTY_VIEW, needs: true }, [from])!.list.used_up_count).toBe(0);
    expect(localList({ ...EMPTY_VIEW, material: ['PETG'] }, [from])!.list.used_up_count).toBeNull();
  });

  it('filters a spool with only a colour code by the name that the server gives it', () => {
    const unnamed = row('1', 'Black A');

    unnamed.spool.colour_name = null as unknown as string;
    unnamed.spool.derived_colour_name = 'Black' as unknown as null;

    expect(labels({ colour: ['black'] }, [loaded({}, [unnamed])])).toEqual(['Black A']);
  });

  it('prefers the answer with the same filters over a newer unfiltered one', () => {
    const filtered = loaded({ needs: true }, [ROWS[2]]);

    expect(labels({ needs: true }, [filtered, loaded()])).toEqual(['Black A']);
  });

  it('has no answer when only a list with other filters was loaded', () => {
    expect(labels({ needs: true }, [loaded({ loaded: true })])).toBeNull();
  });
});
