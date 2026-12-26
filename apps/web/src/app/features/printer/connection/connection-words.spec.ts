import { Stream, StreamSituation, streamRows, streamState } from './connection-words';

const NOW = Date.parse('2026-01-15T17:26:00Z');

const STREAM: Stream = {
  usual_every_s: 5,
  unwatched_every_s: null,
  last_received_at: '2026-01-15T17:21:00Z',
  last_answer_at: '2026-01-15T17:21:00Z',
  lost_today: 0,
  tries_since: 10,
  next_try_at: '2026-01-15T17:26:12Z',
  unreadable: 0,
  problem: 'no_answer',
};

const SITUATION: StreamSituation = {
  isCamera: false,
  isPaused: false,
  isCurrent: true,
  isPrinting: true,
  nowMs: NOW,
};

/** Old, while the server names no problem, as in the gap of the recording. */
const SILENT: Stream = { ...STREAM, problem: null, tries_since: 0, next_try_at: null };

function value(stream: Stream, name: string): string | undefined {
  return streamRows(stream, false, NOW).find((row) => row.name === name)?.value;
}

describe('what a connection card says', () => {
  it('says how long there was no answer and when the next try is', () => {
    expect(streamState(STREAM, SITUATION).words).toBe('No answer for 5 min');
    expect(value(STREAM, 'Next try')).toBe('In 12 s, then every 30 s');
  });

  it('says "Working" only for something recent', () => {
    const recent = { ...SILENT, last_received_at: '2026-01-15T17:25:40Z' };
    const old = { ...SILENT, last_received_at: '2026-01-15T17:25:20Z' };

    expect(streamState(recent, SITUATION).words).toBe('Working');
    expect(streamState(old, SITUATION).words).toBe('No answer for 40 s');
    expect(streamState(SILENT, SITUATION).words).toBe('No answer for 5 min');
  });

  it('gives the camera the time of its slower rhythm', () => {
    const camera = {
      ...SILENT,
      unwatched_every_s: 28,
      last_received_at: '2026-01-15T17:25:10Z',
    };
    const situation = { ...SITUATION, isCamera: true };

    expect(streamState(camera, situation).words).toBe('Working');
    expect(streamState(SILENT, situation).words).toBe('No answer for 5 min');
  });

  it('doesn’t blame a camera that isn’t asked for pictures while nothing prints', () => {
    const state = streamState(SILENT, { ...SITUATION, isCamera: true, isPrinting: false });

    expect(state).toMatchObject({ kind: 'none', words: 'Last picture 5 min ago' });
  });

  it('is not watching while paused, and knows nothing without a current answer', () => {
    const recent = { ...SILENT, last_received_at: '2026-01-15T17:25:55Z' };

    expect(streamState(recent, { ...SITUATION, isPaused: true }).words).toBe('Not watching');
    expect(streamState(recent, { ...SITUATION, isCurrent: false }).words).toBe('Unknown');
  });

  it('leaves out the next try when none is planned and the problem it has no words for', () => {
    const stream = { ...STREAM, next_try_at: null, problem: 'unreadable_status' as const };

    expect(value(stream, 'Next try')).toBeUndefined();
    expect(value(stream, 'Problem')).toBeUndefined();
  });
});
