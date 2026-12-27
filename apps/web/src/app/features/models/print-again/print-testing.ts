/* Set-up for the tests of this folder: synthetic answers of the server. */
import type { PrintAgain } from './print-types';

export function lineOf(change: Partial<PrintAgain['lines'][number]> = {}) {
  return {
    plate_id: 'p1',
    channel: 1,
    need_g: '15.50',
    verdict: 'enough' as const,
    spools: [
      {
        spool: { spool_id: 's1', label: 'Black A', code: 'A1' },
        material: 'PETG',
        colour_name: 'Black',
        colour_hex: null,
        free_g: '183.00',
        copies: 1,
        is_old_reading: false,
        used_by: null,
      },
    ],
    short_g: null,
    doubts: [],
    waste_missing: false,
    ...change,
  } as PrintAgain['lines'][number];
}

export function answerOf(change: Partial<PrintAgain> = {}): PrintAgain {
  return {
    basis: 'basis-1',
    figures_basis: 'figures-1',
    button: 'print_again',
    revision: { revision_id: 'b', label: 'b', is_in_use: true },
    revisions: [{ revision_id: 'b', label: 'b', is_in_use: true }],
    copies: 1,
    files: { files: [], slice_first: [], choices: [] },
    plates: [
      {
        plate_id: 'p1',
        name: 'Plate 1',
        number: '1',
        is_ticked: true,
        lines: [
          {
            channel: 1,
            material: 'PETG',
            colour_name: 'Black',
            colour_hex: null,
            grams: '12.50',
            grams_from: 'slicer',
          },
        ],
        duration_s: 3120,
        duration_from: 'slicer',
        figures: null,
        beside: [],
        state: null,
        waste_missing: false,
      },
    ],
    last_print: null,
    lines: [lineOf()],
    spool_choices: [],
    questions: [],
    changes: [],
    copies_fitting: 1,
    plates_fitting: ['p1'],
    add_spool_g: null,
    has_only_sample_spools: false,
    is_in_plan: false,
    since: null,
    still_needed: [],
    can_add: true,
    times: null,
    ...change,
  } as PrintAgain;
}
