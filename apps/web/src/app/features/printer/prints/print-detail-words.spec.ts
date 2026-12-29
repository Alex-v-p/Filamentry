import { costText, filamentRows, removeText } from './print-detail-words';
import type { PrintPageData } from './timeline';

const SPOOL = { spool_id: 'black', label: 'Black A', code: 'B-04', colour_hex: '#000000' };

const FACTS = {
  lines: [
    { spool: SPOOL, channel: 1, before_g: '192.000', suggested_g: '9.000', origin: 'slicer' },
  ],
  proposal: null,
} as unknown as Parameters<typeof filamentRows>[1];

function page(
  confirmedAt: string | null,
  grams: string | null,
  changes: Partial<PrintPageData> = {},
): PrintPageData {
  return {
    attempt: {
      confirmed_at: confirmedAt,
      waiting_because: null,
      planned_run_id: null,
      usage_lines: [{ spool_id: 'black', channel: 1, grams, provenance: 'manual' }],
    },
    slots_at_start: [],
    cost_lines: [],
    removal: null,
    ...changes,
  } as unknown as PrintPageData;
}

describe('the filament of one print', () => {
  it('marks grams that are not booked as not taken off', () => {
    expect(filamentRows(page(null, null), FACTS)[0]).toEqual(
      expect.objectContaining({ used: '≈9 g', how: 'Estimated, not taken off' }),
    );
  });

  it('shows an open line of a confirmed print as unknown, never as 0', () => {
    const rows = filamentRows(page('2026-01-15T18:00:00Z', null), FACTS);

    expect(rows[0]).toEqual(expect.objectContaining({ used: 'Unknown', how: 'Needs you' }));
  });

  it('names the slot by the number the API gives, before and after confirming', () => {
    const [first] = FACTS!.lines;
    const facts = { ...FACTS!, lines: [first, { ...first, spool: null, channel: 2 }] };
    const confirmed = page('2026-01-15T18:00:00Z', '9.000');

    expect(filamentRows(page(null, null), facts).map((row) => row.slot)).toEqual(['1', '2']);
    expect(filamentRows(confirmed, facts)[0].slot).toBe('1');
  });

  it('hides an automatic zero on an unknown slot and keeps entered and unknown amounts', () => {
    const confirmed = page('2026-01-15T18:00:00Z', '9');
    const [saved] = confirmed.attempt.usage_lines;
    const unknown = { ...saved, spool_id: null, channel: null, provenance: 'slicer' as const };
    const rows = filamentRows(
      {
        ...confirmed,
        attempt: {
          ...confirmed.attempt,
          usage_lines: [
            saved,
            { ...unknown, grams: '0' },
            { ...unknown, grams: '0', provenance: 'manual' },
            { ...unknown, grams: null, after_weigh_in_g: '0' },
          ],
        },
      },
      FACTS,
    );

    expect(rows.map(({ used }) => used)).toEqual(['9 g', '0 g', 'Unknown']);
  });

  it('says what goes back when a print is removed', () => {
    const removal = {
      returned: [{ spool: SPOOL, grams: '9.000' }],
      unchanged: [
        { spool: { ...SPOOL, label: 'Sage 1' }, net_g: null },
        { spool: { ...SPOOL, label: 'White' }, net_g: '180.000' },
      ],
      opens_plate: true,
      plate_name: 'Plate 03',
    } as unknown as PrintPageData['removal'];
    const text = removeText(page('2026-01-15T18:00:00Z', '9.000', { removal }));

    expect(text).toContain('9 g goes back on Black A.');
    expect(text).toContain('Sage 1 stays Unknown.');
    expect(text).toContain('Nothing goes back on White.');
    expect(text).toContain('Plate 03 is open in your plan again.');
  });

  it('promises nothing back when the server names nothing', () => {
    expect(removeText(page('2026-01-15T18:00:00Z', null))).not.toContain('goes back');
  });

  const costLine = (spool: typeof SPOOL | null, channel: number, cost: string | null) =>
    ({ spool, channel, grams: null, cost, is_minimum: false }) as never;

  it('shows the cost of each filament, and an unknown one never as 0', () => {
    const confirmed = page('2026-01-15T18:00:00Z', '9.000', {
      cost_lines: [costLine(SPOOL, 1, '0.279273'), costLine(null, 2, null)],
      cost_exact: '0.279273',
      cost_is_minimum: true,
    });

    expect(filamentRows(confirmed, FACTS)[0].cost).toBe('Cost about € 0.28');
    expect(costText(confirmed)).toBe('Filament cost: at least € 0.28.');
  });

  it('says when the cost is unknown or comes from the estimate', () => {
    const cost_lines = [costLine(SPOOL, 1, null)];

    expect(costText(page(null, null))).toBeNull();
    expect(costText(page(null, null, { cost_lines, cost_exact: null }))).toBe(
      'Filament cost: Unknown.',
    );
    expect(
      costText(page(null, null, { cost_lines, cost_exact: '0.468', cost_is_estimate: true })),
    ).toBe('Filament cost: about € 0.47, from the estimate.');
  });

  it('keeps where proposed grams come from, per spool and slot', () => {
    const unknown = (channel: number) => ({
      spool: null,
      channel,
      before_g: null,
      suggested_g: null,
      origin: null,
    });
    const proposed = (channel: number, grams: string, provenance: string) => ({
      spool_id: null,
      channel,
      grams,
      provenance,
    });
    const facts = {
      lines: [unknown(1), unknown(2)],
      proposal: { lines: [proposed(2, '7.000', 'manual'), proposed(1, '3.000', 'slicer')] },
    } as unknown as Parameters<typeof filamentRows>[1];

    expect(filamentRows(page(null, null), facts).map((row) => [row.used, row.how])).toEqual([
      ['≈3 g', 'Estimated, not taken off'],
      ['7 g', 'Entered by you, not taken off'],
    ]);
  });
});
