import type { InboxPage } from '../data/alert-types';
import { holdNewRows } from './held-rows';

const page = (...ids: string[]) => ({ items: ids.map((id) => ({ id })) }) as InboxPage;

describe('new alerts while the page is open', () => {
  const first = holdNewRows(undefined, 'today', page('a'), false);

  it('wait while the owner is busy further down', () => {
    const next = holdNewRows(first, 'today', page('b', 'a'), true);

    expect(next.page.items.map((row) => row.id)).toEqual(['a']);
    expect(next.waiting).toBe(1);
  });

  it('show at once at the top, and in another list', () => {
    expect(holdNewRows(first, 'today', page('b', 'a'), false).waiting).toBe(0);
    expect(holdNewRows(first, 'camera', page('b'), true).waiting).toBe(0);
  });
});
