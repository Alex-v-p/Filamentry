import { ApiProblem } from '../../../core/api/problem';
import { refusalOf, stillText, undoneText, windowWords } from './undo-words';
import { entry } from './test-entries';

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

describe('the words of the undo window', () => {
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
    expect(refusalOf(entry(), refused({ reason: 'swap_hours_in_sleep', day: 4 })).text).toBe(
      'Can’t be undone: your swap hours on Friday would be in these sleep hours.',
    );
    expect(
      refusalOf(entry(), refused({ reason: 'overlaps_day_at_home', date: '2026-01-24' })).text,
    ).toBe('Can’t be undone: these hours overlap a day at home, 24 Jan.');
  });

  it('says that the spool was weighed again', () => {
    const refusal = refusalOf(correction, refused({ reason: 'newer_weighing', by_event_id: 'e2' }));

    expect(refusal.title).toBe('White was weighed again');
    expect(refusal.newerEventId).toBe('e2');
  });
});
