import { formatAge } from './age';
import { formatDimensions } from './dimensions';
import { formatDuration } from './duration';
import { formatGrams, sumGrams } from './grams';
import { formatDateTime, formatTime, localDay, parseInstant } from './instant';

describe('grams', () => {
  it('adds without floating point errors', () => {
    expect(sumGrams(['0.1', '0.2']).known).toBe('0.300');
    expect(sumGrams(['135.23', '-135.23']).known).toBe('0.000');
    expect(sumGrams(['999999999.999', '0.001']).known).toBe('1000000000.000');
  });

  it('keeps unknown parts apart from the known sum', () => {
    expect(sumGrams(['12.5', null, undefined])).toEqual({
      known: '12.500',
      knownCount: 1,
      unknownCount: 2,
    });
    expect(sumGrams([null]).known).toBeNull();
    expect(sumGrams([]).known).toBe('0.000');
  });

  it('shows two places and rounds halves away from zero', () => {
    expect(formatGrams('12.5')).toBe('12.50 g');
    expect(formatGrams('1.005')).toBe('1.01 g');
    expect(formatGrams('-1.005')).toBe('-1.01 g');
    expect(formatGrams('-0.001')).toBe('0.00 g');
    expect(formatGrams('0')).toBe('0.00 g');
  });

  it.each([null, undefined, '', 'abc', '1e3', '1.0001'])('%s is unknown, not 0', (value) => {
    expect(formatGrams(value)).toBeNull();
  });
});

describe('formatDuration', () => {
  it.each([
    [0, '0 s'],
    [1800, '30 min'],
    [3600, '1 h'],
    [5400, '1 h 30 min'],
    [275_877, '76 h 38 min'],
  ])('%i s reads %s', (seconds, text) => {
    expect(formatDuration(seconds)).toBe(text);
  });

  it('has no text for an unknown duration', () => {
    expect(formatDuration(null)).toBeNull();
    expect(formatDuration(-1)).toBeNull();
  });
});

// The results must not depend on the zone of the machine that runs this.
describe('Europe/Brussels instants', () => {
  it('converts from UTC and finds the local day', () => {
    const now = vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-01-15T17:45:00Z'));
    try {
      expect(formatDateTime('2026-01-15T17:01:00Z')).toBe('today, 18:01');
      expect(formatDateTime('2026-01-13T17:01:00Z')).toBe('Tue 13 Jan, 18:01');
      expect(formatDateTime('2025-12-20T17:01:00Z')).toBe('20 Dec 2025, 18:01');
    } finally {
      now.mockRestore();
    }
    expect(localDay('2026-01-15T23:30:00Z')).toBe('2026-01-16');
  });

  it('skips the hour when the clocks go forward', () => {
    expect(formatTime('2026-03-29T00:59:00Z')).toBe('01:59');
    expect(formatTime('2026-03-29T01:00:00Z')).toBe('03:00');
  });

  it('tells the two 02:30 apart when the clocks go back', () => {
    expect(formatTime('2026-10-25T00:30:00Z')).toBe('02:30 CEST');
    expect(formatTime('2026-10-25T01:30:00Z')).toBe('02:30 CET');
    expect(formatTime('2026-10-25T02:30:00Z')).toBe('03:30');
  });

  it('refuses a time without a zone', () => {
    expect(parseInstant('2026-01-15T17:01:00')).toBeNull();
    expect(formatDateTime(null)).toBeNull();
  });
});

describe('formatAge', () => {
  const now = Date.parse('2026-01-15T12:00:00Z');

  it.each([
    ['2026-01-15T11:59:58Z', 'just now'],
    ['2026-01-15T11:55:00Z', '5 min ago'],
    ['2026-01-13T12:00:00Z', '2 days ago'],
    ['2026-01-15T12:00:03Z', 'just now'],
  ])('%s is %s', (at, text) => {
    expect(formatAge(at, now)).toBe(text);
  });

  it('does not call a time in the future fresh', () => {
    expect(formatAge('2026-01-15T12:05:00Z', now)).toBeNull();
  });
});

describe('formatDimensions', () => {
  it('never assumes millimetres', () => {
    const size = { x: 25, y: 27.004, z: 18 };

    expect(formatDimensions(size, 'mm')?.text).toBe('25 × 27 × 18 mm');
    expect(formatDimensions(size, null)?.unit).toBeNull();
    expect(formatDimensions(size, null)?.text).toContain('unit unknown');
    expect(formatDimensions(null, 'mm')).toBeNull();
  });
});
