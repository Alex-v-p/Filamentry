import { Stream, streamRows, streamState } from './connection-words';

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

function value(stream: Stream, name: string): string | undefined {
  return streamRows(stream, false, NOW).find((row) => row.name === name)?.value;
}

describe('what a connection card says', () => {
  it('says how long there was no answer and when the next try is', () => {
    expect(streamState(STREAM, NOW).words).toBe('No answer for 5 min');
    expect(value(STREAM, 'Next try')).toBe('In 12 s, then every 30 s');
  });

  it('leaves out the next try when none is planned and the problem it has no words for', () => {
    const stream = { ...STREAM, next_try_at: null, problem: 'unreadable_status' as const };

    expect(value(stream, 'Next try')).toBeUndefined();
    expect(value(stream, 'Problem')).toBeUndefined();
  });
});
