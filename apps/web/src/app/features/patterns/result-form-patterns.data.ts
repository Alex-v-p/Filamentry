/** Fixed, synthetic facts for every state of the result form (board J15). Development only. */
import type { components } from '../../core/api/generated/api';
import type { ResultFormInput } from '../../shared/prints/result-form/result-form-types';

type Schemas = components['schemas'];

type Facts = Schemas['ResultFormFacts'];

type Line = Schemas['FormLine'];

type Part = Schemas['PartLine'];

type Attempt = Schemas['AttemptView'];

type Effect = Schemas['ResultEffect'];

export interface PatternScene {
  title: string;

  /** What to press to see the state the cell is about. */
  hint: string;

  input: ResultFormInput;

  facts: Facts;

  attempt: Attempt;

  effect: Effect | null;

  /** How the server answers a save. */
  save: 'never' | 'refused';
}

// --- Spools ----------------------------------------------------------------------------------------

function spool(id: string, label: string, code: string, colour: string) {
  return {
    spool_id: id,
    label,
    code,
    material: 'PETG',
    colour_name: label.split(' ')[0].toLowerCase(),
    colour_hex: colour,
  };
}

const BLACK_A = spool('black-a', 'Black A', 'B-01', '#111111');

const BLACK_B = spool('black-b', 'Black B', 'B-02', '#111111');

const BLACK_C = spool('black-c', 'Black C', 'B-03', '#111111');

const WHITE = spool('white', 'White', 'W-01', '#f4f4f4');

export const SPOOL_ROWS = [BLACK_A, BLACK_C, WHITE].map((one) => ({
  spool: {
    id: one.spool_id,
    label: one.label,
    code: one.code,
    material: one.material,
    colour_name: one.colour_name,
    colour_hex: one.colour_hex,
    derived_colour_name: null,
    is_demo: true,
  },
  brand: null,
  amount: {
    certainty: 'exact',
    net_g: '176',
    estimated_since_g: '0',
  },
}));

// --- Lines, parts and prints -----------------------------------------------------------------------

function line(of: ReturnType<typeof spool> | null, changes: Partial<Line> = {}): Line {
  return {
    spool: of,
    channel: of === WHITE ? 2 : 1,
    before_g: of === WHITE ? '584' : '183',
    suggested_g: '21.54',
    estimate_g: '21.54',
    origin: 'slicer',
    shape_not_checked: false,
    waste_missing: false,
    ...changes,
  };
}

const open = (of: ReturnType<typeof spool> | null, changes: Partial<Line> = {}) =>
  line(of, { suggested_g: null, estimate_g: null, origin: null, ...changes });

function part(name: string, changes: Partial<Part> = {}): Part {
  return {
    revision_id: name,
    model_name: name,
    part_name: name,
    revision_label: 'Revision 1',
    copies: 1,
    good: null,
    failed: null,
    fit: null,
    asks_fit: false,
    ...changes,
  };
}

function facts(changes: Partial<Facts> = {}): Facts {
  return {
    attempt_id: 'print',
    version: 1,
    basis: 'fixed',
    said: 'finished',
    end: { ended_by: '2026-01-15T18:30:00Z', earliest_at: '2026-01-15T18:30:00Z', is_seen: true },
    parts: [part('Test clip', { asks_fit: true })],
    unrecognised_objects: [],
    lines: [line(BLACK_A)],
    same_print: null,
    proposal: null,
    saved: null,
    camera_picture: false,
    can_weigh: true,
    is_demo: true,
    ...changes,
  };
}

function attempt(changes: Partial<Attempt> = {}): Attempt {
  return {
    id: 'print',
    version: 1,
    printer_id: null,
    origin: 'observed',
    state: 'succeeded',
    end: 'ended',
    owner_result: null,
    confirmed_at: null,
    waiting_because: null,
    label: 'Test clip',
    simulated: true,
    is_demo: true,
    plate_id: null,
    planned_run_id: null,
    started_at: '2026-01-15T18:00:00Z',
    ended_after: '2026-01-15T18:30:00Z',
    ended_by: '2026-01-15T18:30:00Z',
    end_seen: true,
    elapsed_s: 1800,
    joined_late: false,
    possible_duplicate: false,
    notes: null,
    has_photo: false,
    match: null,
    contents: [],
    contents_known: true,
    usage_confirmed: false,
    settlement_complete: false,
    settlement_number: null,
    usage_lines: [],
    history_grams: null,
    suggested_lines: [],
    merge_candidates: [],
    removed_at: null,
    form_is_folded: false,
    ...changes,
  };
}

function effect(
  of: ReturnType<typeof spool>,
  before: string,
  after: string,
  changes: Partial<Effect['spools'][number]> = {},
): Effect {
  return {
    spools: [
      {
        spool: of,
        before_g: before,
        after_g: after,
        after_is_at_most: false,
        released_g: '0',
        over_by_g: null,
        new_plates_g: null,
        is_held: false,
        ...changes,
      },
    ],
    is_saved_as: 'done',
    held_unknown_spool: false,
    plan: null,
  };
}

// --- The cells -------------------------------------------------------------------------------------

const rails = [part('Drive rail', { copies: 2 })];

const hoodAndGrille = [part('Front hood'), part('Grille')];

const swapped = (second: ReturnType<typeof spool> | null) => [
  open(BLACK_A, {
    in_slot_until: '2026-01-15T17:10:00Z',
    empty_because: 'changed_during_print',
    together_estimate_g: '21.54',
  }),
  open(second, {
    in_slot_from: '2026-01-15T17:10:00Z',
    empty_because: 'changed_during_print',
    together_estimate_g: '21.54',
  }),
];

interface Cell {
  title: string;

  hint?: string;

  use?: 'confirm' | 'change';

  facts?: Partial<Facts>;

  attempt?: Partial<Attempt>;

  effect?: Effect;

  save?: PatternScene['save'];
}

const CELLS: Cell[] = [
  { title: 'Several copies, one failed', hint: 'Set 1 good', facts: { parts: rails } },
  {
    title: 'Failed, but one part is fine',
    hint: 'Mark Front hood good',
    facts: { said: 'failed', parts: hoodAndGrille, lines: [open(BLACK_B)] },
    attempt: { state: 'failed' },
  },
  {
    title: 'Parts not recognised',
    facts: { parts: [part('Drive rail')], unrecognised_objects: ['Object 3'] },
  },
  { title: 'One part only', effect: effect(BLACK_A, '183', '161.46', { released_g: '27' }) },
  {
    title: 'More than the spool should hold',
    hint: 'Type 240, then Confirm print',
    effect: effect(BLACK_A, '183', '-57', { over_by_g: '57' }),
  },
  { title: 'Another spool was used', hint: 'Press Change' },
  { title: 'Photo', hint: 'Add a photo', facts: { camera_picture: true } },
  { title: 'Saving', hint: 'Press Confirm print', save: 'never' },
  { title: 'Refused', hint: 'Press Confirm print', save: 'refused' },
  { title: 'Closing with something typed', hint: 'Type grams, then Later' },
  {
    title: 'Already confirmed',
    attempt: {
      owner_result: 'good',
      confirmed_at: '2026-01-15T19:02:00Z',
      usage_confirmed: true,
      settlement_complete: true,
    },
  },
  {
    title: 'Ended, result unknown',
    hint: 'Press Confirm print',
    facts: {
      said: 'ended_unseen',
      end: {
        ended_by: '2026-01-15T17:52:00Z',
        earliest_at: '2026-01-15T17:31:00Z',
        is_seen: false,
      },
      lines: [open(BLACK_A)],
    },
    attempt: { state: 'ended_unknown', end_seen: false },
  },
  {
    title: 'A plate that was cancelled',
    facts: { said: 'cancelled', parts: hoodAndGrille, lines: [open(BLACK_A)] },
    attempt: { state: 'cancelled' },
  },
  {
    title: 'Result not known yet',
    hint: 'Choose Don’t know yet and type 21.54',
    facts: { parts: hoodAndGrille },
    effect: effect(BLACK_A, '183', '161.46', { released_g: '27' }),
  },
  {
    title: 'Every kind of filament line',
    hint: 'Add another spool',
    facts: {
      lines: [line(BLACK_A, { suggested_g: '12', origin: 'typed' }), open(null, { channel: 4 })],
    },
  },
  {
    title: 'Grams left empty',
    hint: 'Press Confirm print',
    facts: { said: 'failed', lines: [open(BLACK_A)] },
    attempt: { state: 'failed' },
  },
  {
    title: 'Partly good without a choice',
    hint: 'Partly good, then Confirm print',
    facts: { parts: hoodAndGrille },
  },
  {
    title: 'A cancelled print with one part',
    facts: { said: 'cancelled', lines: [open(BLACK_A)] },
    attempt: { state: 'cancelled' },
  },
  {
    title: 'Two colours, estimated from a .gcode file',
    facts: {
      lines: [
        line(BLACK_A, {
          suggested_g: '2.1',
          estimate_g: '2.1',
          shape_not_checked: true,
          waste_missing: true,
        }),
        line(WHITE, {
          suggested_g: '5.9',
          estimate_g: '5.9',
          shape_not_checked: true,
          waste_missing: true,
        }),
      ],
    },
  },
  {
    title: 'Weighed instead, back in the form',
    facts: {
      said: 'failed',
      parts: hoodAndGrille,
      lines: [line(BLACK_B, { suggested_g: '44', estimate_g: null, origin: 'measured' })],
    },
    attempt: { state: 'failed' },
    effect: effect(BLACK_B, '114', '114'),
  },
  {
    title: 'Weighed during the print, asked',
    facts: {
      lines: [
        line(BLACK_A, {
          question: {
            weighed_at: '2026-01-15T17:40:00Z',
            effective_weighed_at: '2026-01-15T17:40:00Z',
            net_g: '180',
            seen_running: false,
            first_part_g: '12',
          },
        }),
      ],
    },
  },
  {
    title: 'The spool list when you also have your own',
    hint: 'Press Change',
  },
  {
    title: 'Spool changed during the print',
    facts: { said: 'failed', lines: [...swapped(BLACK_C), open(WHITE)] },
    attempt: { state: 'failed' },
  },
  { title: 'Slot unknown from halfway', facts: { lines: swapped(null) } },
  {
    title: 'Change this print',
    use: 'change',
    facts: {
      said: 'failed',
      can_weigh: false,
      lines: [line(BLACK_A, { suggested_g: '9', estimate_g: null, origin: 'typed' })],
    },
    attempt: {
      state: 'failed',
      owner_result: 'failed',
      usage_confirmed: true,
      settlement_complete: true,
      settlement_number: 1,
    },
  },
  {
    title: 'The same print?',
    facts: {
      same_print: {
        kind: 'by_hand',
        other_attempt_id: 'other',
        other_name: 'Split Ethernet sleeve',
        other_started_at: '2026-01-15T18:00:00Z',
        other_ended_by: '2026-01-15T18:35:00Z',
        other_is_counted: false,
        runs: 'ended',
      },
    },
  },
];

export const SCENES: PatternScene[] = CELLS.map((cell, index) => {
  const id = `pattern-${index}`;
  const use = cell.use ?? 'confirm';

  return {
    title: cell.title,
    hint: cell.hint ?? '',
    input: { use, printId: id },
    facts: facts({ attempt_id: id, ...cell.facts }),
    attempt: attempt({ id, ...cell.attempt }),
    effect: cell.effect ?? null,
    save: cell.save ?? 'never',
  };
});
