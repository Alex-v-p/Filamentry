import { morningWords, muteRequest, nextSeven } from './mute-until';

const at = (instant: string) => Date.parse(instant);

describe('how long a kind is muted', () => {
  it('ends at the next 07:00 in Brussels', () => {
    expect(new Date(nextSeven(at('2026-01-15T17:33:00Z'))).toISOString()).toBe(
      '2026-01-16T06:00:00.000Z',
    );
    expect(new Date(nextSeven(at('2026-07-15T02:00:00Z'))).toISOString()).toBe(
      '2026-07-15T05:00:00.000Z',
    );
  });

  it('leaves out "tomorrow" before seven', () => {
    expect(morningWords(at('2026-01-15T17:33:00Z'))).toBe('Until tomorrow 07:00');
    expect(morningWords(at('2026-01-15T04:00:00Z'))).toBe('Until 07:00');
  });

  it('sends an end, a print or nothing', () => {
    const now = at('2026-01-15T17:00:00Z');

    expect(muteRequest('hour', now, null)).toEqual({ until: '2026-01-15T18:00:00.000Z' });
    expect(muteRequest('print', now, 'print-1')).toEqual({ attempt_id: 'print-1' });
    expect(muteRequest('until_on', now, null)).toEqual({});
  });
});
