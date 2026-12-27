/** Synthetic answers of the API, for the specs of the library. */
import type { DeviceStorage, StoredLibrary } from './device-storage';
import type { FactsState } from './library-facts';
import { LIBRARY_FILTERS, LibraryFilters } from './library-filters';
import type { LibraryQuestion } from './library-query';
import type { ModelFacts, ModelStanding, ModelSummary, SavedFilters } from './library-types';

export function standing(changes: Partial<ModelStanding> = {}): ModelStanding {
  return {
    demo_prints: 0,
    failed_unknown_contents: false,
    good_prints: 0,
    has_file: true,
    has_holes: false,
    in_use: [],
    last_result: null,
    needed_parts: 1,
    parts_failed: 0,
    parts_fitting: 0,
    parts_poor_fit: 0,
    parts_printed: 0,
    pieces_missing: false,
    plates_unknown_contents: 0,
    same_file_as: [],
    unreadable_file: false,
    ...changes,
  };
}

export function partInUse(
  changes: Partial<ModelStanding['in_use'][number]> = {},
): ModelStanding['in_use'][number] {
  return {
    fit: null,
    has_failed: false,
    is_printed: false,
    kind: 'needed',
    part_id: 'part-1',
    part_name: null,
    quantity: 1,
    revision_id: 'revision-1',
    revision_label: 'b',
    trouble: null,
    ...changes,
  };
}

export function model(changes: Partial<ModelSummary> = {}): ModelSummary {
  return {
    added_at: '2026-01-01T10:00:00Z',
    archived_at: null,
    best_revisions: [],
    collections: [],
    creator: null,
    favourite: false,
    filaments: [{ material: 'PETG', colour_name: 'Black', colour_hex: '#111111' }],
    id: 'model-1',
    is_demo: false,
    is_simple: true,
    last_opened_at: null,
    last_print: null,
    licence_group: 'unknown',
    matched: {},
    name: 'Cable comb',
    preview_file_id: null,
    preview_state: 'no_file',
    print_count: 0,
    prints_with_unknown_contents: 0,
    proven: false,
    reasons: [],
    revisions_with_file: 1,
    set_quantity: null,
    size_mm: { x: '25', y: '27', z: '11.5' },
    source_kind: 'unknown',
    standing: standing(),
    tags: [],
    ...changes,
  };
}

type Groups = {
  running?: number | null;
  toConfirm?: number;
  plan?: Partial<NonNullable<ModelFacts['plan']['value']>>;
  pieces?: NonNullable<ModelFacts['pieces']['value']>;
  offlineSince?: string;
  beingAdded?: boolean;
};

export function facts(groups: Groups = {}): FactsState {
  const running =
    groups.running === undefined
      ? null
      : {
          attempt_id: 'attempt-1',
          name: 'Test clip',
          progress_pct: { state: 'fresh' as const, value: groups.running },
        };

  return {
    state: 'ready',
    facts: {
      model_id: 'model-1',
      prints: { state: 'ready', value: { running, to_confirm: groups.toConfirm ?? 0 } },
      plan: {
        state: 'ready',
        value: groups.plan
          ? {
              next_start_at: null,
              has_started: false,
              is_tentative: false,
              is_demo: false,
              plates: [],
              spools_in_use: [],
              ...groups.plan,
            }
          : null,
      },
      pieces: { state: 'ready', value: groups.pieces ?? null },
      filament: { state: 'ready', value: null },
      files: {
        state: 'ready',
        value: {
          folder_offline_since: groups.offlineSince ?? null,
          is_being_added: groups.beingAdded ?? false,
        },
      },
    },
  };
}

export function question(
  filters: Partial<LibraryFilters> = {},
  changes: Partial<LibraryQuestion> = {},
): LibraryQuestion {
  const empty = Object.fromEntries(
    Object.entries(LIBRARY_FILTERS).map(([name, codec]) => [name, codec.fallback]),
  ) as LibraryFilters;

  return {
    place: { kind: 'all' },
    filters: { ...empty, ...filters },
    order: { order: 'recent', reversed: false },
    ...changes,
  };
}

/** The copy on this device, kept in memory. */
export function memoryStorage(initial: StoredLibrary | null = null) {
  let library = initial;

  const storage: DeviceStorage = {
    read: async () => library,
    write: async (next) => void (library = next),
    readPreview: async () => null,
    writePreview: async () => undefined,
    keepPreviews: async () => undefined,
    clear: async () => void (library = null),
  };

  return { storage, stored: () => library };
}

export function savedFilters(changes: Partial<SavedFilters> = {}): SavedFilters {
  return {
    collection_ids: [],
    colours: [],
    creators: [],
    estimates: [],
    favourites_only: false,
    fits: [],
    last_results: [],
    licence_groups: [],
    loaded_only: false,
    materials: [],
    printers: [],
    reverse: false,
    sizes: [],
    source_kinds: [],
    tag_ids: [],
    without_collection: false,
    ...changes,
  } as SavedFilters;
}
