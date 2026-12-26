/** Synthetic amounts for the tests of the texts. */
import type { AmountOut, LastWeighing } from '../data/filament-types';

export function amount(changes: Partial<AmountOut> = {}): AmountOut {
  return {
    certainty: 'measured',
    net_g: '192.00',
    is_upper_bound: false,
    estimated_since_g: '0',
    reserved_g: '0',
    listed_g: '0',
    free_g: '192.00',
    free_unknown_until: null,
    new_plates_g: '192.00',
    short_g: null,
    short_is_at_least: false,
    expected_left_g: '192.00',
    estimated_use_g: '0',
    extra_held_g: '0',
    uncounted_weighing_is_reason: false,
    amount_misses_waste: false,
    reserved_misses_waste: false,
    prints_miss_waste: false,
    ...changes,
  };
}

export function weighing(changes: Partial<LastWeighing> = {}): LastWeighing {
  return {
    measured_at: '2026-01-13T12:00:00Z',
    gross_g: '392.00',
    tare_g: '200.00',
    tare_is_guess: false,
    during_print: false,
    empty_weight_missing: false,
    is_whole_story: true,
    ...changes,
  };
}
