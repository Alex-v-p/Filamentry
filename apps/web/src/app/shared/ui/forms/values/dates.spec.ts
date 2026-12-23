import { DateRules, dayProblem, dayRangeText, dayText, parseDay, shortDayText } from './date-text';
import { localMoment, missingTimeProblem, resolveLocalTime } from './local-time';
import { parseTime } from './time-text';

const TODAY = '2026-01-15';

function read(text: string, rules: Partial<DateRules> = {}) {
  return parseDay(text, { today: TODAY, ...rules }).value;
}

describe('parseTime', () => {
  it.each([
    ['1815', '18:15'],
    ['18.15', '18:15'],
    ['18:15', '18:15'],
    ['6:15 pm', '18:15'],
    ['6:15PM', '18:15'],
    ['815', '08:15'],
    ['12:05 am', '00:05'],
    ['12 pm', '12:00'],
    ['0:00', '00:00'],
    ['18', '18:00'],
    ['7', '07:00'],
  ])('reads %s as %s', (text, time) => {
    expect(parseTime(text).value).toBe(time);
  });

  it.each(['25:00', '18:60', '24:00', '13:00 pm', '18:', 'noon'])('refuses %s', (text) => {
    expect(parseTime(text)).toEqual({ value: null, problem: expect.any(String) });
  });

  it('accepts 24:00 only as an end', () => {
    expect(parseTime('2400', { isEnd: true }).value).toBe('24:00');
    expect(parseTime('24:01', { isEnd: true }).problem).not.toBeNull();
  });
});

describe('parseDay', () => {
  it.each([
    ['19/1', '2026-01-19'],
    ['19-1-2026', '2026-01-19'],
    ['19.1.26', '2026-01-19'],
    ['19 jan', '2026-01-19'],
    ['19 January 2027', '2027-01-19'],
    ['Mon 19 Jan 2026', '2026-01-19'],
    ['2026-01-19', '2026-01-19'],
    ['tomorrow', '2026-01-16'],
    ['Yesterday', '2026-01-14'],
  ])('reads %s as %s', (text, day) => {
    expect(read(text)).toBe(day);
  });

  it('takes the nearest year, and the nearest allowed one when there are limits', () => {
    expect(read('28 dec')).toBe('2025-12-28');
    expect(read('28 dec', { earliest: TODAY })).toBe('2026-12-28');
    expect(read('1 mar', { latest: TODAY })).toBe('2025-03-01');
    expect(read('29 feb')).toBe('2024-02-29');
  });

  it.each(['31 feb', '32/1', '19', '19 foo', '29-2-2026'])('refuses %s', (text) => {
    expect(parseDay(text, { today: TODAY })).toEqual({ value: null, problem: expect.any(String) });
  });

  it('says why a day outside the limits is refused', () => {
    const upcoming = { today: TODAY, earliest: TODAY };
    const past = { today: TODAY, latest: TODAY };

    expect(dayProblem('2026-01-14', upcoming)).toBe('That’s yesterday. Choose today or later.');
    expect(dayProblem('2026-01-16', past)).toBe('That’s after today. Choose today or earlier.');
    expect(dayProblem(TODAY, upcoming)).toBeNull();
  });

  it('leaves out the year only where the same day is read back', () => {
    expect(shortDayText('2026-01-19', { today: TODAY })).toBe('Mon 19 Jan');
    expect(shortDayText('2026-12-11', { today: TODAY })).toBe('Fri 11 Dec 2026');
    expect(shortDayText('2026-12-11', { today: TODAY, earliest: TODAY })).toBe('Fri 11 Dec');
  });

  it('writes days and ranges, with the year where it is needed', () => {
    expect(dayText('2026-01-19')).toBe('Mon 19 Jan 2026');
    expect(dayText('2026-01-15', TODAY)).toBe('Thu 15 Jan');
    expect(dayRangeText({ from: '2026-01-05', to: '2026-01-14' }, TODAY)).toBe('5 to 14 Jan');
    expect(dayRangeText({ from: '2025-12-28', to: '2026-01-04' }, TODAY)).toBe(
      '28 Dec 2025 to 4 Jan 2026',
    );
  });
});

describe('local time in Europe/Brussels', () => {
  it('refuses 02:30 on 29 March 2026, when the clock skips it', () => {
    expect(resolveLocalTime('2026-03-29', '02:30')).toEqual({
      exists: false,
      jumpFrom: '02:00',
      jumpTo: '03:00',
      jumpInstant: '2026-03-29T01:00:00.000Z',
    });
    expect(missingTimeProblem('2026-03-29', '02:30')).toContain('Choose 03:00 or later.');
    expect(missingTimeProblem('2026-03-29', '03:00')).toBeNull();
    expect(missingTimeProblem('2026-03-28', '02:30')).toBeNull();
  });

  it('uses the first 02:30 on 25 October 2026', () => {
    expect(resolveLocalTime('2026-10-25', '02:30')).toEqual({
      exists: true,
      instant: '2026-10-25T00:30:00.000Z',
    });
  });

  it.each([
    ['2026-01-15', '18:16', '2026-01-15T17:16:00.000Z'],
    ['2026-07-15', '18:16', '2026-07-15T16:16:00.000Z'],
    ['2026-03-29', '03:00', '2026-03-29T01:00:00.000Z'],
    ['2026-10-25', '03:00', '2026-10-25T02:00:00.000Z'],
    ['2026-10-24', '24:00', '2026-10-24T22:00:00.000Z'],
  ])('turns %s %s into %s', (day, time, instant) => {
    expect(resolveLocalTime(day, time)).toEqual({ exists: true, instant });
  });

  it('uses another time zone when asked, and reads instants back', () => {
    expect(resolveLocalTime('2026-01-15', '12:00', 'America/New_York')).toEqual({
      exists: true,
      instant: '2026-01-15T17:00:00.000Z',
    });
    expect(localMoment(Date.parse('2026-01-15T23:30:00Z'))).toEqual({
      day: '2026-01-16',
      time: '00:30',
    });
  });
});
