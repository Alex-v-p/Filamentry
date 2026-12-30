/** Synthetic answers of the server for the tests of weighing. */
import type { SpoolRef, WeighResult } from '../data/filament-types';
import { amount } from '../text/test-amounts';
import type { HoldOut, PrintInQuestion, WeighPreview } from './weigh-types';

export function spoolRef(changes: Partial<SpoolRef> = {}): SpoolRef {
  return {
    id: 'spool-b',
    code: 'B-05',
    label: 'Black B',
    material: 'PETG',
    colour_name: 'black',
    colour_hex: '#111111',
    derived_colour_name: null,
    is_demo: false,
    ...changes,
  };
}

export function print(changes: Partial<PrintInQuestion> = {}): PrintInQuestion {
  return {
    attempt_id: 'print-1',
    name: 'Two-tone label',
    started_at: '2026-01-15T17:01:00Z',
    is_certain: true,
    has_estimate: false,
    can_have_ended: false,
    result_known: true,
    same_print_open: false,
    ...changes,
  };
}

export function hold(changes: Partial<HoldOut> = {}): HoldOut {
  return {
    held_as: 'reservation',
    phase: 'planned',
    label: 'plate 06, Front hood and grille',
    grams: '150',
    estimate_g: '135.23',
    print_id: null,
    planned_run_id: 'run-6',
    channel: 1,
    counts: true,
    is_certain: true,
    waste_missing: false,
    other_spools: [],
    ...changes,
  };
}

export function planOfSpool(
  changes: Partial<NonNullable<WeighPreview['plan']>> = {},
): NonNullable<WeighPreview['plan']> {
  return {
    spool_id: 'black-a',
    needs_g: '150',
    still_fits: true,
    short_g: null,
    at_least: false,
    waste_missing: false,
    used_by: null,
    plates: [],
    ...changes,
  };
}

export function preview(changes: Partial<WeighPreview> = {}): WeighPreview {
  return {
    spool: spoolRef(),
    question: null,
    before: amount({ net_g: '158', reserved_g: '150', free_g: '8' }),
    after: amount({ net_g: '155', reserved_g: '150', free_g: '5' }),
    reading_net_g: '155',
    delta_g: '-3',
    not_counted: null,
    holds: [hold()],
    prints: [],
    used_g: null,
    other_spool_stays_open: false,
    below_empty_by_g: null,
    measures: null,
    plan: planOfSpool(),
    ...changes,
  };
}

export function result(changes: Partial<WeighResult> = {}): WeighResult {
  return {
    spool: spoolRef(),
    issues: [],
    undo: null,
    event_id: 'event-1',
    weigh_in_id: 'weigh-in-1',
    before: amount({ net_g: '158' }),
    after: amount({ net_g: '155' }),
    reading_net_g: '155',
    delta_g: '-3',
    not_counted: null,
    saved_with: null,
    measures: null,
    plan: planOfSpool(),
    ...changes,
  };
}
