import { RunRow, actionBlock, actionLabel, runProgress, runStatus, usedThings } from './run-words';

const STOPPED: RunRow = {
  id: 'run',
  sort: 'tags',
  status: 'cancelled',
  asked_at: '2026-01-15T17:16:00Z',
  started_at: null,
  finished_at: '2026-01-15T17:17:00Z',
  done: null,
  total: null,
  place: null,
  subject: null,
  stop_reason: 'ai_off',
  button: 'try_again',
  button_off: 'ai_off',
  sample: false,
};

describe('AI run words', () => {
  it('keeps the reason for runs stopped by turning AI off (D8 criterion 20)', () => {
    expect(runStatus(STOPPED)).toBe('Stopped, AI was turned off');
    expect(actionLabel(STOPPED, false)).toBe('Try again');
    expect(actionBlock(STOPPED, true)).toBe('Needs AI');
  });

  it('names a missing sample answer in Latest runs', () => {
    expect(
      runStatus({
        ...STOPPED,
        sort: 'question',
        status: 'failed',
        stop_reason: 'no_sample_answer',
      }),
    ).toBe('The sample AI has no answer for this');
  });

  it('uses the given progress for a partly finished run', () => {
    const run: RunRow = { ...STOPPED, done: 3, total: 8, button: 'continue' };

    expect(runProgress(run)).toBe('3 of 8 models done');
    expect(actionLabel(run, true)).toBe('Continue');
    expect(runProgress({ ...run, total: null })).toBeNull();
  });

  it('describes grouped camera checks using the server’s count', () => {
    const run: RunRow = { ...STOPPED, sort: 'camera_checks', done: 51, total: null };

    expect(runProgress(run)).toBe('Checked 51 pictures');
    expect(runProgress({ ...run, done: null })).toBeNull();
  });

  it('only names known input kinds and keeps missing usage unknown', () => {
    expect(
      usedThings([
        { kind: 'revision', count: 2 },
        { kind: 'print', count: 2 },
        { kind: 'unrecognised', count: 3 },
      ]),
    ).toBe('2 revisions, 2 prints');
    expect(usedThings([])).toBeNull();
  });
});
