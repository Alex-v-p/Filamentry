import type { ImportRow } from '../data/import-types';
import { pickRecent } from './recent-imports';

const row = (id: string, status: ImportRow['status']) => ({ id, status }) as ImportRow;

describe('recent imports on the add page', () => {
  it('shows one being checked, two that need you and one added', () => {
    const rows = [
      row('a', 'ready'),
      row('b', 'ready'),
      row('c', 'question'),
      row('d', 'checking'),
      row('e', 'waiting'),
      row('f', 'added'),
    ];

    expect(pickRecent(rows).map((one) => one.id)).toEqual(['a', 'b', 'd', 'f']);
  });

  it('fills a missing kind with the next newest', () => {
    const rows = ['a', 'b', 'c', 'd', 'e'].map((id) => row(id, 'ready'));

    expect(pickRecent(rows).map((one) => one.id)).toEqual(['a', 'b', 'c', 'd']);
  });
});
