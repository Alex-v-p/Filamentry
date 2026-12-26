import { describe, expect, it } from 'vitest';

import type { HistoryPrint, ModelDetail } from '../data/model-types';
import {
  HistoryFilters,
  filterRows,
  historyRows,
  resultWords,
  revisionChoices,
  totals,
  totalsText,
} from './history-values';

function print(change: Partial<HistoryPrint>): HistoryPrint {
  return {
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
          label: 'b',
          prints: [
            print({ finished_at: '2026-01-12T12:00:00Z' }),
            print({ finished_at: null, outcome: 'cancelled' }),
          ],
        },
        { label: 'a', prints: [print({ outcome: 'failed' }), print({ outcome: 'unknown' })] },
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

  it('counts a partly good print as good', () => {
    const partly = print({ outcome: 'failed', copies_good: 1, copies_failed: 1 });

    expect(resultWords(partly)).toBe('Partly good, 1 of 2');
  });
});
