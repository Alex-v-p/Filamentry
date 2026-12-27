import { endText } from './page-text';
import { timelineDescription } from './timeline-text';

const now = '2026-01-15T17:16:00Z';

const totals = {
  last_print_ends_at: '2026-01-19T21:15:00Z',
  off_bed_at: '2026-01-20T06:00:00Z',
  plates_planned: 2,
  plates_total: 2,
} as unknown as Parameters<typeof endText>[0];

describe('tentative times', () => {
  it('says "about" with the time the print can come off the bed', () => {
    expect(endText(totals, now, true)).toBe(
      'The last print ends about Monday at 22:15, tentative, and can come off the bed from ' +
        'about Tuesday at 07:00. 2 of 2 plates.',
    );
  });

  it('says it in the timeline in words', () => {
    const bar = {
      runId: 'r1',
      label: '05 Lid',
      colourHex: null,
      startAt: '2026-01-15T18:00:00Z',
      endsAt: '2026-01-15T20:00:00Z',
      waitsForFit: false,
      isFinished: false,
      startIsTentative: true,
      endIsTentative: true,
    };

    expect(timelineDescription([bar])).toContain(
      '05 Lid, about Thu 15 Jan 19:00 to about 21:00, tentative.',
    );
  });
});
