import { filamentRows, removeText } from './print-detail-words';
import type { PrintPageData } from './timeline';

const SPOOL = { spool_id: 'black', label: 'Black A', code: 'B-04', colour_hex: '#000000' };

const FACTS = {
  lines: [
    { spool: SPOOL, channel: 0, before_g: '192.000', suggested_g: '9.000', origin: 'slicer' },
  ],
  proposal: null,
} as unknown as Parameters<typeof filamentRows>[1];

function page(confirmedAt: string | null, grams: string | null): PrintPageData {
  return {
    attempt: {
      confirmed_at: confirmedAt,
      waiting_because: null,
      planned_run_id: null,
      usage_lines: [{ spool_id: 'black', channel: 0, grams, provenance: 'manual' }],
    },
    slots_at_start: [],
  } as unknown as PrintPageData;
}

describe('the filament of one print', () => {
  it('marks grams that are not booked as not taken off', () => {
    expect(filamentRows(page(null, null), FACTS)[0]).toEqual(
      expect.objectContaining({ used: '9 g', how: 'Estimated, not taken off' }),
    );
  });

  it('shows an open line of a confirmed print as unknown, never as 0', () => {
    const rows = filamentRows(page('2026-01-15T18:00:00Z', null), FACTS);

    expect(rows[0]).toEqual(expect.objectContaining({ used: 'Unknown', how: 'Needs you' }));
    expect(removeText(page('2026-01-15T18:00:00Z', null), rows)).not.toContain('goes back');
  });

  it('says what goes back when a print is removed', () => {
    const confirmed = page('2026-01-15T18:00:00Z', '9.000');

    expect(removeText(confirmed, filamentRows(confirmed, FACTS))).toContain(
      '9 g goes back on Black A, unless it was weighed since.',
    );
  });
});
