import { describe, expect, it } from 'vitest';

import type { HistoryPrint, ModelDetail } from '../data/model-types';
import {
  HistoryFilters,
  filterRows,
  historyRows,
  resultWords,
  revisionChoices,
  revisionText,
  totals,
  totalsText,
  usedText,
} from './history-values';

let lastPrint = 0;

function print(change: Partial<HistoryPrint>): HistoryPrint {
  lastPrint += 1;

  return {
    attempt_id: `p${lastPrint}`,
    outcome: 'success',
    finished_at: '2026-01-10T12:00:00Z',
    copies_good: null,
    copies_failed: null,
    material: 'PETG',
    colour_name: 'black',
    ...change,
  } as HistoryPrint;
}

const DETAIL = {
  parts: [
    {
      revisions: [
        {
          id: 'rb',
          label: 'b',
          prints: [
            print({ finished_at: '2026-01-12T12:00:00Z' }),
            print({ finished_at: null, outcome: 'cancelled' }),
          ],
        },
        {
          id: 'ra',
          label: 'a',
          prints: [print({ outcome: 'failed' }), print({ outcome: 'unknown' })],
        },
      ],
    },
  ],
  prints_with_unknown_contents: [print({ finished_at: '2025-03-01T12:00:00Z' })],
} as unknown as ModelDetail;

const NO_FILTERS: HistoryFilters = { result: 'all', revision: null, filament: null, year: null };

describe('the print history of a model', () => {
  const rows = historyRows(DETAIL);

  it('puts the unconfirmed one on top and unknown dates last', () => {
    expect(rows[0].print.outcome).toBe('unknown');
    expect(rows.at(-1)!.print.outcome).toBe('cancelled');
  });

  it('counts confirmed prints only', () => {
    expect(totals(rows)).toEqual({ confirmed: 4, good: 2, failed: 1, cancelled: 1 });
    expect(totalsText(totals(rows))).toContain('1 cancelled');
  });

  it('keeps an unconfirmed print out of every result filter', () => {
    for (const result of ['good', 'failed', 'cancelled'] as const) {
      const found = filterRows(rows, { ...NO_FILTERS, result }, ['b', 'a']);

      expect(found.map((row) => row.print.outcome)).not.toContain('unknown');
    }
  });

  it('filters by an unknown revision and by year', () => {
    expect(filterRows(rows, { ...NO_FILTERS, revision: 'unknown' }, ['b', 'a'])).toHaveLength(1);
    expect(filterRows(rows, { ...NO_FILTERS, year: '2025' }, ['b', 'a'])).toHaveLength(1);
  });

  it('lists the four newest revisions and takes older ones together', () => {
    const choices = revisionChoices(['f', 'e', 'd', 'c', 'b', 'a'], []);

    expect(choices.map((one) => one.value)).toEqual(['f', 'e', 'd', 'c', 'older']);
    expect(revisionChoices(['e', 'd', 'c', 'b', 'a'], [])).toHaveLength(5);
  });

  describe('one plate with two parts of the model', () => {
    const both = (first: Partial<HistoryPrint>, second: Partial<HistoryPrint>) =>
      historyRows({
        parts: [
          {
            revisions: [{ id: 'ra', label: 'a', prints: [print({ attempt_id: 'one', ...first })] }],
          },
          {
            revisions: [
              { id: 'rb', label: 'b', prints: [print({ attempt_id: 'one', ...second })] },
            ],
          },
        ],
        prints_with_unknown_contents: [],
      } as unknown as ModelDetail);

    it('is one print of both revisions', () => {
      const found = both({ grams: '4.500' }, { grams: '8.200' });

      expect(totals(found)).toEqual({ confirmed: 1, good: 1, failed: 0, cancelled: 0 });
      expect(revisionText(found[0])).toBe('Revisions a and b');
      expect(found[0].print.grams).toBe('12.700');
      expect(filterRows(found, { ...NO_FILTERS, revision: 'b' }, ['b', 'a'])).toHaveLength(1);
    });

    it('has unknown grams as soon as those of one part are unknown', () => {
      expect(both({ grams: '4.500' }, { grams: null })[0].print.grams).toBeNull();
    });

    it('shows the corrected whole-plate grams once even when the split is unknown', () => {
      const [row] = both(
        { outcome: 'failed', grams: null, plate_grams: '44' },
        { outcome: 'failed', grams: null, plate_grams: '44' },
      );

      expect(row.print.grams).toBe('44');
    });

    it('is partly good when one of the two failed', () => {
      const [row] = both(
        { outcome: 'failed', copies_good: 1, copies_failed: 0 },
        { outcome: 'failed', copies_good: 0, copies_failed: 1 },
      );

      expect(resultWords(row.print)).toBe('Partly good, 1 of 2');
    });
  });

  it('counts a partly good print as good', () => {
    const partly = print({ outcome: 'failed', copies_good: 1, copies_failed: 1 });

    expect(resultWords(partly)).toBe('Partly good, 1 of 2');
  });
});

describe('usedText', () => {
  const line = (grams: string | null, after: string | null) => ({
    grams,
    after_weigh_in_g: after,
  });

  it('gives the grams of the print when they are known', () => {
    expect(usedText('12.700', [line('12.7', null)])).toBe('12.7 g');
    expect(usedText(null, [line('44', null)])).toBe('44 g');
    expect(usedText('12.7', [line('44', null)])).toBe('44 g');
  });

  it('says at least when only what came after a weighing is known', () => {
    expect(usedText(null, [line(null, '20')])).toBe('At least 20 g');
    expect(usedText(null, [line('5', null), line(null, '20')])).toBe('At least 25 g');
    expect(usedText(null, [line('44', null), line(null, null)])).toBe('At least 44 g');
  });

  it('stays unknown without a known part', () => {
    expect(usedText(null, [line(null, null)])).toBe('Unknown');
    expect(usedText(null, [line(null, '0')])).toBe('Unknown');
    expect(usedText(null, [])).toBe('Unknown');
  });
});
