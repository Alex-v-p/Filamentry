import { PAGE } from './page-testing';
import type { PrintData } from './page-types';
import { headlineFacts, headlineState, stateText } from './page-view';

const NOW = Date.parse('2026-01-15T20:00:00Z');

const PRINT = { label: 'Test clip', ended_by: '2026-01-15T18:30:00Z', end_seen: false };

describe('the facts for the headline', () => {
  it('says that the app is out of reach before anything the server said last', () => {
    const contact = { isAppReached: false, isStatusLost: true };

    expect(headlineState({ ...PAGE, state: 'printing' }, contact)).toBe('app_not_reached');
  });

  it('keeps the end of a print when the status is lost, but nothing that goes on', () => {
    const contact = { isAppReached: true, isStatusLost: true };
    const headline = PRINT as PrintData;

    expect(headlineState({ ...PAGE, state: 'finished', headline }, contact)).toBe('finished');
    expect(headlineState({ ...PAGE, state: 'printing', headline }, contact)).toBe('status_lost');
    expect(headlineState({ ...PAGE, state: 'idle' }, contact)).toBe('status_lost');
    expect(headlineState({ ...PAGE, state: 'no_free_connection' }, contact)).toBe(
      'no_free_connection',
    );
  });

  it('takes the end of an ended print, seen or not', () => {
    const page = { ...PAGE, state: 'finished' as const, headline: PRINT as PrintData };
    const facts = headlineFacts(page, 'finished', NOW);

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
