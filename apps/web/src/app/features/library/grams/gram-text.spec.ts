import { GramRow, aboutPlate, gramsWords, rowName, spoolWords } from './gram-text';

const NOW = Date.parse('2026-01-15T17:16:00Z');

function row(changes: Partial<GramRow> = {}): GramRow {
  return {
    model: {
      id: 'model-1',
      name: 'Sleeve',
      is_demo: false,
      favourite: false,
      preview_state: 'no_file',
      preview_file_id: null,
      needed_parts: 1,
      good_prints: 1,
      has_file: true,
    },
    plate: null,
    planned: null,
    plates_total: 1,
    more_matching_plates: 0,
    material: 'PETG',
    colour_name: 'Black',
    grams: '12.5',
    source: 'slicer',
    estimate_state: 'current',
    waste_missing: false,
    reserve_g: '17',
    on_spools: null,
    ...changes,
  };
}

const verdict: NonNullable<GramRow['on_spools']> = {
  model_id: 'model-1',
  state: 'cannot_judge',
  plates_total: 1,
  distinct_plates: 1,
  plates_fitting: null,
  left_out_optional: [],
  other_spool_has_enough: false,
  colour_change_waste_missing: false,
};

describe('a row of "Filament needed"', () => {
  it('never shows unknown grams as a number', () => {
    expect(gramsWords(row({ grams: null }))).toBe('Unknown');
  });

  it('names the plate only when the model has several', () => {
    const plate = { plate_id: 'p', name: 'Clip test', number: '01' };

    expect(rowName(row({ plate }))).toBe('Sleeve');
    expect(rowName(row({ plate, plates_total: 12 }))).toBe('Sleeve, plate 01');
  });

  it('does not repeat a plate that is only called by its number', () => {
    const plate = { plate_id: 'p', name: 'Plate 1', number: '1' };

    expect(aboutPlate(row({ plate }))).toBeNull();
  });

  it('says nothing about the spools for an estimate without a verdict', () => {
    expect(spoolWords(row(), NOW)).toEqual({
      text: '17 g with spare.',
      isAmber: false,
      warning: null,
    });
  });

  it('says what the plan holds for a planned plate', () => {
    const planned = {
      planned_run_id: 'run-1',
      plate_id: 'p',
      starts_at: '2026-01-15T18:16:00Z',
      is_tentative: false,
      reserved_g: '27',
    };

    expect(spoolWords(row({ planned }), NOW)?.text).toBe('Planned tonight at 19:16, 27 g reserved');
    expect(spoolWords(row({ planned: { ...planned, starts_at: null } }), NOW)?.text).toBe(
      'Planned, time unknown, 27 g reserved',
    );
  });

  it('says which print holds the spool', () => {
    const reason = {
      code: 'spool_in_use' as const,
      is_only_spool: false,
      spool: { spool_id: 'b', label: 'Black A', code: 'B-04' },
      print: { attempt_id: 'a', name: 'Two-tone label', end: 'running' as const },
    };

    expect(spoolWords(row({ on_spools: { ...verdict, reason } }), NOW)?.warning).toBe(
      'Can’t say yet: Two-tone label is still printing from Black A B-04.',
    );
  });
});
