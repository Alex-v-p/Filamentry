/** Synthetic rows and answers for the tests of the page. */
import type { FilamentList } from '../data/filament-types';
import { amount, weighing } from '../text/test-amounts';

export function row(id: string, label: string, changes: object = {}) {
  return {
    spool: {
      id,
      code: `B-0${id}`,
      label,
      material: 'PETG',
      colour_name: 'Black',
      colour_hex: '#111111',
      derived_colour_name: null,
      is_demo: false,
    },
    brand: null,
    amount: amount(),
    reserved_plates: 0,
    cannot_be_used_up: null,
    last_weighing: weighing(),
    needs_weighing: false,
    why_not_free: null,
    is_before_running_print: false,
    slot: null,
    ...changes,
  };
}

export function list(changes: object = {}): FilamentList {
  const items = [row('1', 'Black A'), row('2', 'Black B')];

  return {
    items,
    total: items.length,
    spools_in_use: items.length,
    matching: items.length,
    matching_samples: 0,
    counts_own_only: true,
    sample_spools: 0,
    choices: { everything: 2, materials: [], colours: [], needs_weighing: 0, loaded: 0 },
    free_total: null,
    in_the_way: [],
    used_up_count: 0,
    used_up: [],
    ...changes,
  } as FilamentList;
}
