import { facts, model, standing } from '../data/library-testing';
import { FactsOptions, factsLine, neededAmount, platesSentence } from './facts-line';

const NOW = Date.parse('2026-01-15T17:16:00Z');

const options = (changes: Partial<FactsOptions> = {}): FactsOptions => ({
  nowMs: NOW,
  context: 'normal',
  ...changes,
});

const colour = (name: string) => ({ material: 'PETG', colour_name: name, colour_hex: null });

describe('factsLine', () => {
  it.each([
    ['the size, halves rounded up', {}, 'Black, 25 × 27 × 12 mm'],
    [
      'the number of parts, never a size',
      { filaments: [colour('White'), colour('Black')], standing: standing({ needed_parts: 7 }) },
      'White and black, 7 parts',
    ],
    ['the set', { set_quantity: 3 }, 'Black, set of 3'],
    ['revisions without a size', { size_mm: null, revisions_with_file: 3 }, 'Black, 3 revisions'],
    ['an unknown size', { size_mm: null }, 'Black, size unknown'],
    ['a file without a colour', { filaments: [] }, 'Colour unknown, 25 × 27 × 12 mm'],
    [
      'neither file nor licence',
      { filaments: [], size_mm: null, standing: standing({ has_file: false }) },
      'Size and licence unknown',
    ],
    [
      'four colours',
      { filaments: ['Red', 'Blue', 'White', 'Black'].map(colour) },
      '4 colours, 25 × 27 × 12 mm',
    ],
  ])('shows %s', (_case, changes, expected) => {
    expect(factsLine(model(changes), facts(), options())).toBe(expected);
  });

  it('tells two models of one name apart by their collection', () => {
    const twin = model({ collections: [{ id: 'one', name: 'Incoming' }] });

    expect(factsLine(twin, facts(), options({ hasNameTwin: true }))).toBe('Black, in Incoming');
  });

  it('shows the grams of the plates when they are asked for, unknown kept unknown', () => {
    const state = facts();
    const grams = {
      known_g: null,
      is_complete: false,
      unknown_plates: [],
      pieces_not_counted: 0,
      waste_missing: false,
      source: null,
    };

    if (state.state === 'ready') {
      state.facts.filament.value = { grams, on_hand: {} as never };
    }

    expect(factsLine(model(), state, options({ context: 'grams' }))).toBe('Black, grams unknown');
  });

  it('says which pieces a total leaves out', () => {
    const state = facts();
    const grams = {
      known_g: '25.00',
      is_complete: false,
      unknown_plates: [],
      pieces_not_counted: 1,
      waste_missing: false,
      source: null,
    };

    if (state.state === 'ready') {
      state.facts.filament.value = { grams, on_hand: {} as never };
    }

    expect(factsLine(model(), state, options({ context: 'grams' }))).toBe(
      'At least 25.00 g, 1 piece not counted',
    );
  });
});

describe('grams from the last print', () => {
  it('are written as they were, without zeros at the end', () => {
    const grams = {
      known_g: '12.700',
      is_complete: true,
      pieces_not_counted: 0,
      source: 'last_print' as const,
      unknown_plates: [],
      waste_missing: false,
    };

    expect(neededAmount(grams)).toBe('12.7 g');
    expect(neededAmount({ ...grams, source: 'slicer' })).toBe('12.70 g');
  });
});

describe('platesSentence', () => {
  function sentence(fitting: number | null, total: number, wasteMissing = false) {
    const state = facts();

    if (state.state === 'ready') {
      state.facts.filament.value = {
        grams: {} as never,
        on_hand: {
          plates_fitting: fitting,
          plates_total: total,
          colour_change_waste_missing: wasteMissing,
        } as never,
      };
    }

    return platesSentence(state);
  }

  it.each([
    ['the only plate', 1, 1, 'Fits your filament.'],
    ['the only plate not fitting', 0, 1, 'Doesn’t fit your filament.'],
    ['all plates', 12, 12, 'All 12 plates fit your filament.'],
    ['some plates', 11, 12, '11 of 12 plates fit your filament.'],
    ['no plate', 0, 12, 'None of the 12 plates fit your filament.'],
    ['nothing that can be told', null, 12, null],
  ])('tells %s', (_case, fitting, total, expected) => {
    expect(sentence(fitting, total)).toBe(expected);
  });

  it('never says a plain "Fits" without the colour-change waste', () => {
    expect(sentence(1, 1, true)).toBe('Fits your filament, without colour-change waste.');
  });
});
