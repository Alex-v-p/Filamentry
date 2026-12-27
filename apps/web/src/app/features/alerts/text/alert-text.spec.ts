import type { InboxOutcome, InboxStatus } from '../data/alert-types';
import { actionWords, mutedUntilWords, rowMark, rowState } from './alert-text';

/** One line per row of board C39, then the ends of C19. */
const ROWS: [string, InboxStatus, InboxOutcome | null, string | null][] = [
  ['failed', 'to_look_at', 'result_not_noted', 'Result not noted'],
  ['result unknown', 'to_confirm', null, 'To confirm'],
  ['needs you', 'to_look_at', 'needs_you', 'Needs you'],
  ['temperature', 'open', 'still_low', 'Still low'],
  ['camera', 'open', 'still_lost', 'Still lost'],
  ['camera lost twice', 'open', 'lost_again', 'Lost again'],
  ['status', 'open', 'still_lost', 'Still lost'],
  ['status back', 'back', null, 'Back, still open'],
  ['hours', 'open', 'outside_your_hours', 'Outside your hours'],
  ['filament short', 'open', 'does_not_fit', 'Doesn’t fit'],
  ['reminder', 'open', 'your_reminder', 'Your reminder'],
  ['room in the plan', 'open', 'no_action_needed', 'No action needed'],
  ['finished', 'to_confirm', null, 'To confirm'],
  ['failed, noted', 'result_noted', null, 'You noted the result'],
  ['cancelled', 'open', 'cancelled', 'Cancelled'],
  ['camera back', 'closed_by_itself', 'camera_back', 'Camera is back'],
  ['status closed', 'closed_by_itself', 'status_back', 'Status is back'],
  ['temperature ended', 'closed_by_itself', 'normal_again', 'Normal again'],
  ['weighed', 'closed_by_itself', 'weighed', 'Weighed'],
  ['confirmed', 'closed_by_itself', 'confirmed', 'Confirmed'],
  ['planned', 'closed_by_itself', 'planned', 'Planned'],
  ['kept out', 'closed_by_itself', 'kept_out', 'Kept out'],
  ['no longer fits', 'closed_by_itself', 'no_longer_fits', 'No longer fits'],
  ['paused watching', 'paused_watching', null, 'You paused watching'],
  ['muted', 'muted', 'still_lost', 'Muted'],
  ['camera seen as', 'not_reviewed', null, 'Not reviewed'],
  ['looks fine', 'looks_fine', null, 'Looks fine'],
  ['nothing to add', 'open', null, null],
];

describe('the words of an alert', () => {
  it.each(ROWS)('says it for %s', (_, status, outcome, words) => {
    expect(rowState({ status, outcome })?.words ?? null).toBe(words);
  });

  it('names the spool on the button of a reminder', () => {
    const subject = { kind: 'spool', id: '1', name: 'White W-02', code: 'W-02' };

    expect(actionWords({ action: 'weigh_spool', action_subject: subject })).toBe('Weigh White');
    expect(actionWords({ action: null, action_subject: null })).toBeNull();
  });

  it('gives a reminder the scale', () => {
    const row = { category: 'low_stock', outcome: 'your_reminder', action: 'weigh_spool' } as const;

    expect(rowMark(row).icon).toBe('scale');
  });
});

describe('how long a kind stays muted', () => {
  const muted = (until: string | null, attempt: string | null = null) =>
    mutedUntilWords({ until, until_attempt_id: attempt }, '2026-01-15');

  it('says when it comes back', () => {
    expect(muted('2026-01-16T06:00:00Z')).toBe('until tomorrow 07:00');
    expect(muted('2026-01-15T18:31:00Z')).toBe('until 19:31');
    expect(muted(null, 'print')).toBe('until this print ends');
    expect(muted(null)).toBe('until you turn it on');
  });
});
