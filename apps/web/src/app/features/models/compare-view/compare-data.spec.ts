import { describe, expect, it } from 'vitest';

import { amountText } from '../compare/compare-words';
import type { ModelPageView } from '../data/model-types';
import { comparisonOf, defaultSides } from './compare-data';

function side(change: Record<string, unknown> = {}) {
  return {
    model_id: 'm',
    model_name: 'Sleeve',
    revision_id: 'a',
    label: 'a',
    status: 'not_checked',
    is_in_use: false,
    note: null,
    material: null,
    used_g: null,
    estimate: null,
    print_time_s: null,
    last_good_print: null,
    view_stored_file_id: null,
    size: { value: null, mm_per_unit: null, origin: null },
    ...change,
  };
}

describe('compare', () => {
  it('opens with the one in use on the right and the next older one on the left', () => {
    const page = {
      revisions: [
        { id: 'c', added_at: '3', is_in_use: false },
        { id: 'b', added_at: '2', is_in_use: true },
        { id: 'a', added_at: '1', is_in_use: false },
      ],
    } as unknown as ModelPageView;

    expect(defaultSides(page)).toEqual(['a', 'b']);
  });

  it('never turns an unknown into a number', () => {
    const found = comparisonOf({
      first: side(),
      second: side({ revision_id: 'b' }),
      is_same_model: true,
      rows: [
        { row: 'height', differences: [{ code: 'cant_compare', amount: null, unit: null }] },
        { row: 'estimate', differences: [] },
      ],
    } as never);

    expect(found.rows[0].left).toEqual({ kind: 'unknown' });
    expect(found.rows[0].difference).toEqual({ code: 'cannot_compare' });
    expect(found.rows[1].left).toEqual({ kind: 'no_estimate' });
    expect(found.left.unitOrigin).toBe('unknown');
  });

  it('signs a difference from the left to the right', () => {
    const found = comparisonOf({
      first: side(),
      second: side(),
      is_same_model: true,
      rows: [
        { row: 'height', differences: [{ code: 'shorter', amount: '6', unit: 'mm' }] },
        { row: 'used', differences: [{ code: 'less', amount: '0.5', unit: 'g' }] },
      ],
    } as never);

    expect(found.rows[0].difference).toEqual({ code: 'height', mm: -6 });
    expect(found.rows[1].difference).toMatchObject({ code: 'grams', grams: '-0.500' });
  });

  it('says "At least" when the estimate of a plate is missing', () => {
    const estimate = { known_g: '12.500', is_complete: false };
    const found = comparisonOf({
      first: side({ estimate }),
      second: side({ estimate: { ...estimate, is_complete: true } }),
      is_same_model: true,
      rows: [{ row: 'estimate', differences: [] }],
    } as never);

    expect(amountText(found.rows[0].left)).toBe('At least 12.50 g');
    expect(amountText(found.rows[0].right)).toBe('12.50 g');
  });

  it('never calls a revision printed that has no good print', () => {
    const found = comparisonOf({
      first: side({ status: 'fits' }),
      second: side(),
      is_same_model: true,
      rows: [{ row: 'result', differences: [] }],
    } as never);

    expect(amountText(found.rows[0].left)).toBe('Fits');
  });
});
