/** Synthetic data for the tests of the spool page. */
import type { components } from '../../../core/api/generated/api';
import { amount } from '../text/test-amounts';
import type { SpoolData } from './spool-words';

type Hold = components['schemas']['HoldOut'];

type Page = SpoolData['page'];

export function hold(changes: Partial<Hold> = {}): Hold {
  return {
    held_as: 'whole_spool',
    phase: 'planned',
    label: 'Desk hook',
    grams: '150',
    estimate_g: '135.23',
    print_id: null,
    planned_run_id: null,
    channel: null,
    counts: true,
    is_certain: true,
    waste_missing: false,
    other_spools: [],
    ...changes,
  };
}

export function spoolData(changes: Partial<Page> = {}): SpoolData {
  const page: Page = {
    spool: {
      id: 'black-a',
      code: 'B-04',
      label: 'Black A',
      material: 'PETG',
      colour_name: 'Black',
      colour_hex: null,
      derived_colour_name: null,
      is_demo: false,
    },
    amount: amount(),
    last_weighing: null,
    needs_weighing: false,
    why_not_free: null,
    holds: [],
    prints_in_the_way: [],
    slot: null,
    slots: [],
    last_print: null,
    cannot_be_used_up: null,
    can_be_deleted: false,
    retired_at: null,
    ...changes,
  };

  // The note only reads these of the description.
  const spool = { id: 'black-a', saved_tare_g: '199', tare_copied_from: 'Black D' };

  return { page, spool: spool as SpoolData['spool'] };
}
