import { describe, expect, it } from 'vitest';

import { FigureSet, figureRows } from './figure-rows';

function setOf(origin: 'gcode' | 'typed', grams: (string | null)[]): FigureSet {
  return {
    summary: {
      estimate_id: 'e1',
      origin,
      state: 'not_confirmed',
      place: 'beside',
      model_file_id: null,
      for_filaments: null,
      waits_for_revision_id: null,
    },
    channels: grams.map((amount, index) => ({
      channel: index + 1,
      material: 'PLA',
      colour_name: index === 0 ? 'Black' : 'White',
      colour_hex: null,
      grams: amount,
    })),
    not_used: [],
    total_grams: '13.10',
    state_of_grams: grams.includes(null) ? 'incomplete' : 'not_confirmed',
    duration_s: null,
    verdict: {
      state: 'not_confirmed',
      reason: null,
      differences: [],
      not_checked: [],
      not_compared: [],
      missing_in_both: [],
      has_project: false,
      shape_reading: 'read',
      by_date: null,
    },
    shape_not_checked: false,
    colour_change_waste: null,
    conflicts: [],
    is_confirmed: false,
    asks_shape: false,
    grams_include_waste: null,
    more_file_ids: [],
    outcome_key: 'k',
  };
}

describe('the words of a set of figures', () => {
  it('gives no total for two colours of a plain .gcode', () => {
    const rows = figureRows(setOf('gcode', ['10.00', '3.10']), []);

    expect(rows.total).toBeNull();
    expect(rows.colours).toHaveLength(2);
  });

  it('keeps an unknown time and colour unknown, never zero', () => {
    const rows = figureRows(setOf('typed', ['10.00', null]), []);

    expect(rows.time).toBe('Time unknown');
    expect(rows.colours[1]).toContain('Unknown');
    expect(rows.source).toBe('Entered by you');
  });
});
