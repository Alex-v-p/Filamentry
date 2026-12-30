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

  it('keeps the displayed cutoff through refreshes until the waiting alerts are shown', () => {
    const initial = { ...page('a'), as_of: '2026-01-15T17:31:00Z' };
    const arrival = { ...page('b', 'a'), as_of: '2026-01-15T17:32:00Z' };
    const refreshed = { ...page('c', 'b', 'a'), as_of: '2026-01-15T17:33:00Z' };
    const before = holdNewRows(undefined, 'today', initial, false);
    const held = holdNewRows(before, 'today', arrival, true);
    const stillHeld = holdNewRows(held, 'today', refreshed, true);

    expect(held.page.as_of).toBe(initial.as_of);
    expect(stillHeld.page.as_of).toBe(initial.as_of);
    expect(stillHeld.waiting).toBe(2);

    const opened = holdNewRows(stillHeld, 'today', refreshed, false);
    expect(opened.page.as_of).toBe(refreshed.as_of);
    expect(opened.waiting).toBe(0);
  });

  it('show at once at the top, and in another list', () => {
    expect(holdNewRows(first, 'today', page('b', 'a'), false).waiting).toBe(0);
    expect(holdNewRows(first, 'camera', page('b'), true).waiting).toBe(0);
  });
});
