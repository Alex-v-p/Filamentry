import { PrintPageData, Stretch, lanePieces, timelineRows } from './timeline';

const PAGE = {
  attempt: {
    state: 'failed',
    started_at: '2026-01-15T17:00:00Z',
    ended_after: '2026-01-15T17:30:00Z',
    ended_by: '2026-01-15T17:40:00Z',
    end_seen: false,
  },
  start_is: 'seen',
  progress_pct: 51,
  last_seen_at: null,
} as PrintPageData;

const GAP = {
  kind: 'status_gap',
  began_at: '2026-01-15T17:10:00Z',
  ended_at: '2026-01-15T17:20:00Z',
  values: {},
} as unknown as Stretch;

describe('what was seen of a print', () => {
  it('names a gap and gives the report after an unseen end as a report', () => {
    const rows = timelineRows(PAGE, [GAP], true);

    expect(rows.map((row) => row.what)).toEqual([
      'Started',
      'Status not observed',
      'First report after that: failed at 51 %',
    ]);
  });

  it('leaves the end out while not every row is loaded', () => {
    expect(timelineRows(PAGE, [GAP], false).length).toBe(2);
  });

  it('never fills in a gap or an unseen end', () => {
    const pieces = lanePieces(PAGE, [GAP], 'status');

    expect(pieces.map((piece) => [Math.round(piece.widthPct), piece.isGap])).toEqual([
      [25, false],
      [25, true],
      [25, false],
      [25, true],
    ]);
  });
});
