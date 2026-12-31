import { ApiProblem } from '../../../core/api/problem';
import { entry } from './test-entries';
import { asPlainText } from './undo-reasons';
import { kindNowText, refusalOf, stillText, undoneText, windowWords } from './undo-words';

const TODAY = '2026-01-15';

const correction = entry({
  action: 'spool.tare_corrected',
  topic: 'filament',
  items: [
    {
      kind: 'spool',
      id: 'white',
      name: 'White',
      code: 'W-02',
      facts: {},
      sentence: [],
      detail: [],
      is_gone: false,
      corrected_by_event_id: null,
    },
  ],
});

const preview = {
  changes: {},
  facts: { amounts: [{ spool_id: 'white', net_g_before: '584', net_g_after: '566' }] },
};

const refused = (context: Record<string, unknown>) =>
  new ApiProblem({
    kind: 'problem',
    status: 409,
    code: 'cannot_be_undone',
    detail: 'This can’t be undone any more.',
    context,
  });

it('links a plan refusal to the current plan in the same words as the planner', () => {
  const refusal = refusalOf(entry({ action: 'plan.accepted' }), refused({}), TODAY);

  expect(refusal.open).toEqual({ words: 'Open plan', page: '/planner' });
});

const textOf = (context: Record<string, unknown>) =>
  asPlainText(refusalOf(entry(), refused(context), TODAY).reason);

/** How the kind stays after an undo that would have muted it again. */
const kindNow = (changes: Record<string, unknown> = {}) => ({
  muted: true,
  muted_until: null,
  until_attempt_id: null,
  // 18:35 on 15 January.
  now: '2026-01-15T17:35:00Z',
  ...changes,
});

describe('the words of the undo window', () => {
  it('says how many pictures an undo would delete', () => {
    const reason = 'pictures_would_go';

    expect(textOf({ reason, alerts: 2, pictures: 5 })).toBe(
      'Can’t be undone: it would delete 5 pictures of alerts.',
    );
    expect(textOf({ reason, alerts: 1, pictures: 1 })).toBe(
      'Can’t be undone: it would delete 1 picture of alerts.',
    );
  });

  it('asks about a corrected weight as board F12.1', () => {
    expect(windowWords(correction, preview)).toMatchObject({
      title: 'Undo the corrected weight?',
      keep: 'Keep 584 g',
      confirm: 'Undo the correction',
    });
    expect(undoneText(correction, preview)).toBe('White is back to 566 g');
    expect(stillText(correction, preview)).toBe('White still has 584 g.');
  });

  it('asks about anything else as board F12.16', () => {
    expect(windowWords(entry(), { changes: {}, facts: {} })).toMatchObject({
      title: 'Undo this change?',
      keep: 'Keep it',
      confirm: 'Undo',
    });
  });

  it('gives D9’s reason for hours that can’t come back', () => {
    expect(textOf({ reason: 'swap_hours_in_sleep', day: 4 })).toBe(
      'Can’t be undone: your swap hours on Friday would be in these sleep hours.',
    );
    expect(textOf({ reason: 'overlaps_day_at_home', date: '2026-01-24' })).toBe(
      'Can’t be undone: these hours overlap a day at home, 24 Jan.',
    );
    expect(textOf({ reason: 'overlaps_day_at_home', date: '2025-12-28' })).toBe(
      'Can’t be undone: these hours overlap a day at home, 28 Dec 2025.',
    );
  });

  it('says that the spool was weighed again', () => {
    const refusal = refusalOf(
      correction,
      refused({ reason: 'newer_weighing', by_event_id: 'e2' }),
      TODAY,
    );

    expect(refusal.title).toBe('White was weighed again');
    expect(refusal.newerEventId).toBe('e2');
  });

  it('says what the newer value is', () => {
    const text = textOf({
      reason: 'changed_since',
      by_occurred_at: '2026-01-15T16:55:00Z',
      newer_changes: { name: { from: 'Cable comb', to: 'Comb' } },
    });

    expect(text).toContain('You changed this name again on Thu 15 Jan, 17:55, to “Comb”.');
  });

  it.each(['mute_ended', 'mute_end_passed', 'print_already_ended', 'print_not_running'])(
    'leads from “%s” to the page where a kind is muted',
    (reason) => {
      expect(refusalOf(entry({ topic: 'alerts' }), refused({ reason }), TODAY).open).toEqual({
        words: 'Which alerts you get',
        page: '/alerts/settings',
      });
    },
  );

  it('adds how the kind is now, only when an undo would mute it again', () => {
    const nowOf = (context: Record<string, unknown>) =>
      refusalOf(entry(), refused(context), TODAY).now;

    expect(nowOf({ reason: 'mute_end_passed', kind_now: kindNow({ muted: false }) })).toBe(
      'You can mute it again under Which alerts you get.',
    );
    expect(nowOf({ reason: 'mute_ended' })).toBeNull();
  });

  it('says until when a kind stays muted', () => {
    const until = (muted_until: string) => kindNowText(kindNow({ muted_until }));

    expect(kindNowText(kindNow({ muted: false }))).toBe(
      'You can mute it again under Which alerts you get.',
    );
    expect(until('2026-01-15T19:00:00Z')).toBe('It stays muted until 20:00.');
    expect(until('2026-01-16T06:00:00Z')).toBe('It stays muted until tomorrow 07:00.');
    expect(until('2026-01-18T06:00:00Z')).toBe('It stays muted until 18 Jan, 07:00.');
    expect(kindNowText(kindNow({ until_attempt_id: 'print-1' }))).toBe(
      'It stays muted until this print ends.',
    );
    expect(kindNowText(kindNow())).toBe('It stays muted.');
  });

  it('still says plainly that it can’t be undone for a reason it doesn’t know', () => {
    expect(textOf({ reason: 'something_new' })).toBe('Can’t be undone.');
  });

  it('keeps the sentence of the server for another answer', () => {
    const undone = new ApiProblem({
      kind: 'problem',
      status: 409,
      code: 'already_undone',
      detail: 'This was already undone.',
      context: { by_event_id: 'e2' },
    });

    expect(asPlainText(refusalOf(entry(), undone, TODAY).reason)).toBe('This was already undone.');
  });

  it('names the setting and its newer value, and where to change it', () => {
    const refusal = refusalOf(
      entry({ topic: 'settings', action: 'ai.controls_changed' }),
      refused({
        reason: 'changed_since',
        by_event_id: 'e2',
        by_occurred_at: '2026-01-15T16:55:00Z',
        newer_changes: { auto_generate: { from: true, to: false } },
        newer_detail: 'Suggest tags for new models on to off.',
      }),
      TODAY,
    );

    expect(asPlainText(refusal.reason)).toBe(
      'You changed this again on Thu 15 Jan, 17:55. Suggest tags for new models on to off. Change it in Settings instead.',
    );
    expect(refusal.open).toEqual({ words: 'Open settings', page: '/settings' });
  });

  it('calls a weighing a weighing when a newer one counts', () => {
    const textFor = (action: string) =>
      asPlainText(
        refusalOf({ ...correction, action }, refused({ reason: 'newer_weighing' }), TODAY).reason,
      );

    expect(textFor('spool.weighed')).toBe('Undoing the old weighing has no effect on it.');
    expect(textFor('spool.tare_corrected')).toBe('Undoing the old correction has no effect on it.');
    expect(textFor('spool.undone')).toBe('Undoing the older change has no effect on it.');
  });
});
