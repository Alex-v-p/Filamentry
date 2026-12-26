import { HoursGroup, WHOLE_DAY, endsNextDay, hoursOnDay, readHours } from './hours';

function hoursLong({ from, to }: { from: string; to: string }): number {
  return (Date.parse(to) - Date.parse(from)) / 3_600_000;
}

describe('readHours', () => {
  it('reads rows that touch without calling it an overlap', () => {
    const rows = [
      { from: '700', to: '0800' },
      { from: '08:00', to: '24:00' },
    ];

    expect(readHours(rows)).toEqual({
      value: [
        { from: '07:00', to: '08:00' },
        { from: '08:00', to: '24:00' },
      ],
      mistakes: [],
    });
  });

  it('blames the start or the end of the later row for an overlap', () => {
    const first = { from: '07:00', to: '08:00' };

    expect(readHours([first, { from: '07:30', to: '09:00' }]).mistakes).toEqual([
      {
        row: 1,
        part: 'from',
        message: 'This overlaps with 07:00 to 08:00. Start at 08:00 or later.',
        isEmpty: false,
      },
    ]);
    expect(readHours([first, { from: '06:00', to: '07:30' }]).mistakes[0]).toMatchObject({
      row: 1,
      part: 'to',
    });
  });

  it('counts the hours after midnight of a row that ends the next day', () => {
    const night = { from: '22:00', to: '02:00' };

    expect(endsNextDay(night)).toBe(true);
    expect(readHours([night, { from: '01:00', to: '03:00' }]).mistakes).toHaveLength(1);
    expect(readHours([night, { from: '02:00', to: '03:00' }]).mistakes).toHaveLength(0);
  });

  it('refuses an equal start and end, but not a whole day', () => {
    expect(readHours([{ from: '18:00', to: '18:00' }]).mistakes).toHaveLength(1);
    expect(readHours([{ from: '24:00', to: '08:00' }]).mistakes[0]).toMatchObject({ part: 'from' });
    expect(readHours([WHOLE_DAY]).mistakes).toHaveLength(0);
  });

  it('tells an empty part from one that is wrong', () => {
    const { value, mistakes } = readHours([{ from: '', to: '25:00' }]);

    expect(value).toEqual([]);
    expect(mistakes.map(({ part, isEmpty }) => [part, isEmpty])).toEqual([
      ['from', true],
      ['to', false],
    ]);
  });
});

describe('readHours over the days of a week', () => {
  const FRIDAY = 4;
  const SATURDAY = 5;
  const SUNDAY = 6;
  const night = { from: '22:00', to: '01:00' };
  const morning = { from: '00:30', to: '09:00' };

  const mistakesOn = (days: number[], rows: (typeof night)[], others: HoursGroup[] = []) =>
    readHours(rows, { days, others }).mistakes;

  it('does not compare a night with the early hours of the same day', () => {
    expect(mistakesOn([SATURDAY], [night, morning])).toEqual([]);
  });

  it('counts a night on the next day, also of another group', () => {
    const friday = [{ days: [FRIDAY], rows: [night] }];

    expect(mistakesOn([SATURDAY], [morning], friday)).toMatchObject([{ row: 0, part: 'from' }]);
    expect(mistakesOn([SUNDAY], [morning], friday)).toEqual([]);
  });

  it('runs from Sunday night into Monday', () => {
    const monday = [{ days: [0], rows: [morning] }];

    expect(mistakesOn([SUNDAY], [night], monday)).toMatchObject([{ part: 'to' }]);
  });

  it('advises a later start when a row overlaps at both ends', () => {
    const { mistakes } = readHours([
      { from: '22:00', to: '08:00' },
      { from: '07:00', to: '23:00' },
    ]);

    // Ending earlier would leave the overlap until 08:00.
    expect(mistakes).toMatchObject([{ row: 1, part: 'from' }]);
  });

  it('lets a group of several days overlap itself', () => {
    expect(mistakesOn([0, 1], [night, morning])).toHaveLength(1);
  });
});

describe('hoursOnDay', () => {
  it('makes a whole day as long as the clock change makes it', () => {
    expect(hoursLong(hoursOnDay('2026-01-15', WHOLE_DAY))).toBe(24);
    expect(hoursLong(hoursOnDay('2026-03-29', WHOLE_DAY))).toBe(23);
    expect(hoursLong(hoursOnDay('2026-10-25', WHOLE_DAY))).toBe(25);
  });

  it('starts at the jump when the start is skipped, and at the first of two times', () => {
    const row = { from: '02:30', to: '04:00' };

    expect(hoursOnDay('2026-03-29', row).from).toBe('2026-03-29T01:00:00.000Z');
    expect(hoursOnDay('2026-10-25', row).from).toBe('2026-10-25T00:30:00.000Z');
  });

  it('ends on the next day', () => {
    expect(hoursOnDay('2026-01-15', { from: '22:00', to: '02:00' })).toEqual({
      from: '2026-01-15T21:00:00.000Z',
      to: '2026-01-16T01:00:00.000Z',
    });
  });
});
