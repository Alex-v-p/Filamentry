import { slotStays } from './slot-stays';

const NOW = Date.parse('2026-01-15T18:00:00Z');

function when(loadedFrom: string, loadedUntil: string | null, sinceUnknown = false): string {
  const stay = {
    slot_kind: 'feeder' as const,
    channel: 1,
    loaded_from: loadedFrom,
    loaded_until: loadedUntil,
    since_unknown: sinceUnknown,
  };

  return slotStays([stay], NOW)[0].when;
}

describe('a stay in a slot', () => {
  it('uses lower-case today for a stay that is still open', () => {
    expect(when('2026-01-15T07:00:00Z', null)).toBe('Since today, 08:00');
  });

  it('gives the times of a stay within one day, and one time within one minute', () => {
    expect(when('2026-01-15T09:00:00Z', '2026-01-15T11:00:00Z')).toBe('15 Jan, 10:00 to 12:00');
    expect(when('2026-01-15T09:00:00Z', '2026-01-15T09:00:40Z')).toBe('15 Jan, 10:00');
  });

  it('gives only the end when the start is unknown', () => {
    expect(when('2026-01-15T09:00:00Z', '2026-01-15T11:00:00Z', true)).toBe('Until 15 Jan');
  });
});
