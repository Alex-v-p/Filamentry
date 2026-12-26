import { PAGE } from './page-testing';
import type { PrintData } from './page-types';
import { headlineFacts, headlineState, stateText } from './page-view';

const NOW = Date.parse('2026-01-15T20:00:00Z');

const PRINT = { label: 'Test clip', ended_by: '2026-01-15T18:30:00Z', end_seen: false };

describe('the facts for the headline', () => {
  it('says that the app is out of reach before anything the server said last', () => {
    expect(headlineState({ ...PAGE, state: 'printing' }, false)).toBe('app_not_reached');
  });

  it('takes the end of an ended print, seen or not', () => {
    const page = { ...PAGE, state: 'finished' as const, headline: PRINT as PrintData };
    const facts = headlineFacts(page, true, NOW);

    expect(facts.endedAt).toBe('2026-01-15T18:30:00Z');
    expect(facts.isEndSeen).toBe(false);
  });
});

describe('the sentence under the headline', () => {
  const input = { page: PAGE, state: 'idle' as const, nowMs: NOW, pausedAt: null, nextTryAt: null };

  it('says when the last print of today ended, with "before" when nobody saw it', () => {
    const page = {
      ...PAGE,
      last_end: { ended_by: '2026-01-15T17:36:00Z', earliest_at: null, is_seen: false },
    };

    expect(stateText({ ...input, page })).toBe('The last print ended before 18:36.');
  });

  it('doesn’t name the end of a print from another day', () => {
    const page = {
      ...PAGE,
      last_end: { ended_by: '2026-01-13T17:36:00Z', earliest_at: null, is_seen: true },
    };

    expect(stateText({ ...input, page })).toContain('Nothing printed yet today');
  });
});
