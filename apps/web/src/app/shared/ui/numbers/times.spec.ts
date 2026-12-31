import { formatDayPeriod, formatWhen, weightAge } from './times';

// Thursday 15 January 2026, 18:16 in Brussels.
const NOW = Date.parse('2026-01-15T17:16:00Z');

const text = (value: string | null, options = {}) => formatWhen(value, NOW, options)?.text ?? null;

describe('formatWhen', () => {
  it('is relative under an hour ago', () => {
    expect(text('2026-01-15T17:15:52Z', { style: 'live' })).toBe('8 s ago');
    expect(text('2026-01-15T17:15:52Z')).toBe('Just now');
    expect(text('2026-01-15T17:11:00Z')).toBe('5 min ago');
    expect(text('2026-01-15T17:11:00Z', { style: 'moment' })).toBe('today, 18:11');
  });

  it('names the day by how far away it is', () => {
    expect(text('2026-01-15T18:01:00Z')).toBe('today, 19:01');
    expect(text('2026-01-16T06:00:00Z')).toBe('tomorrow, 07:00');
    expect(text('2026-01-14T19:05:00Z')).toBe('yesterday, 20:05');
    expect(text('2026-01-19T08:49:00Z')).toBe('Mon 19 Jan, 09:49');
    expect(text('2026-01-04T08:00:00Z')).toBe('Sun 4 Jan');
    expect(text('2025-11-12T08:00:00Z')).toBe('12 Nov 2025');
    expect(text('2025-11-12T08:00:00Z', { withTime: true })).toBe('12 Nov 2025, 09:00');
  });

  it('keeps the hours of the next six days across New Year', () => {
    const newYearsEve = Date.parse('2025-12-30T11:00:00Z');
    const when = formatWhen('2026-01-02T08:49:00Z', newYearsEve, { style: 'moment' });

    expect(when?.text).toBe('Fri 2 Jan, 09:49');
  });

  it('marks a time that is not certain', () => {
    expect(text('2026-01-15T18:01:00Z', { expected: true })).toBe('about 19:01');
  });

  it('has no text for an unknown time', () => {
    expect(text(null)).toBeNull();
    expect(text('2026-01-15T18:00:00')).toBeNull();
  });

  it('gives the full time for a relative one', () => {
    expect(formatWhen('2026-01-15T17:16:00Z', NOW)?.full).toBe('Thu 15 Jan, 18:16');
  });
});

describe('formatWhen for demo items and line starts', () => {
  it('writes a full date with the year instead of "today" or an age', () => {
    expect(text('2026-01-15T17:11:00Z', { fullDate: true })).toBe('Thu 15 Jan 2026, 18:11');
  });

  it('gives the first word a capital at the start of a line', () => {
    expect(text('2026-01-15T18:01:00Z', { capital: true })).toBe('Today, 19:01');
  });
});

describe('weightAge', () => {
  it('is old after 30 days', () => {
    expect(weightAge('2025-12-16T12:00:00Z', NOW)).toMatchObject({ days: 30, isOld: false });
    expect(weightAge('2025-12-15T12:00:00Z', NOW)).toMatchObject({ days: 31, isOld: true });
    expect(weightAge('2026-01-13T12:00:00Z', NOW)?.text).toBe('2 days ago');
    expect(weightAge(null, NOW)).toBeNull();
  });

  it('counts calendar days, and the owner chooses when a reading is old', () => {
    expect(weightAge('2026-01-14T22:00:00Z', NOW)?.text).toBe('yesterday');
    expect(weightAge('2026-01-10T12:00:00Z', NOW, 4)).toMatchObject({ days: 5, isOld: true });
  });
});

describe('formatDayPeriod', () => {
  it('says the month once', () => {
    expect(formatDayPeriod('2026-01-05T12:00:00Z', '2026-01-14T12:00:00Z', NOW)).toBe(
      '5 to 14 Jan',
    );
  });
});
