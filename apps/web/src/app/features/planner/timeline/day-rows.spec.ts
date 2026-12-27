import type { TimelineBar } from '../data/plan-types';
import { barText, dayRows, weekFrom } from './day-rows';

const bar = (startAt: string, endsAt: string | null, label = '10 Lower panel'): TimelineBar => ({
  runId: startAt,
  label,
  number: '10',
  colourHex: '#111111',
  startAt,
  endsAt,
  waitsForFit: false,
  isFinished: false,
});

describe('dayRows', () => {
  it('carries a print over midnight into the next row', () => {
    const rows = dayRows([bar('2026-01-15T22:00:00Z', '2026-01-16T02:00:00Z')], [], null);

    expect(rows.map((row) => row.day)).toEqual(['2026-01-15', '2026-01-16']);
    expect(rows[0].pieces[0].cutEnd).toBe(true);
    expect(rows[1].pieces[0].cutStart).toBe(true);
  });

  it('gives the day the clocks go forward 23 hours', () => {
    const rows = dayRows([bar('2026-03-29T10:00:00Z', '2026-03-30T10:00:00Z')], [], null);

    expect(rows.map((row) => row.hours)).toEqual([23, 24]);
  });

  it('shows seven days from today of a longer plan', () => {
    const rows = dayRows(
      [bar('2026-01-10T10:00:00Z', '2026-01-25T10:00:00Z')],
      [],
      '2026-01-14T10:00:00Z',
    );

    expect(weekFrom(rows, '2026-01-14T10:00:00Z').map((row) => row.day)[0]).toBe('2026-01-14');
    expect(weekFrom(rows, '2026-01-14T10:00:00Z')).toHaveLength(7);
  });

  it('names a print in full, by its number, or not at all, never cut off', () => {
    const [row] = dayRows([bar('2026-01-15T08:00:00Z', '2026-01-15T11:00:00Z')], [], null);
    const [piece] = row.pieces;

    expect(barText(piece, 2000)).toBe('10 Lower panel');
    expect(barText(piece, 300)).toBe('10');
    expect(barText(piece, 100)).toBe('');
  });
});
