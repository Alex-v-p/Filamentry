/** Synthetic examples. Each factory call returns an isolated set for a spec or pattern. */
import type {
  DropSummary,
  HomeReads,
  Issue,
  PrintResult,
  QueueForecast,
  QueueItem,
  QuickResult,
  ResultFormFacts,
  StockReview,
  UploadReceipt,
} from './quick-contracts';

function id(n: number): string {
  return `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
}

export function makeQuickFixtures() {
  const asOf = '2026-01-15T13:09:00Z';
  const review: StockReview = {
    review_id: id(1),
    attempt_id: id(2),
    settlement_number: 1,
    from_spool_id: id(3),
    to_spool_id: id(4),
    grams: '24',
  };
  const unknown: ResultFormFacts = {
    attempt_id: null,
    basis: 'draft',
    version: null,
    said: 'by_hand',
    end: { ended_by: null, earliest_at: null, is_seen: false },
    parts: [],
    unrecognised_objects: [],
    lines: [
      {
        spool: null,
        channel: null,
        estimate_g: null,
        suggested_g: null,
        origin: null,
        shape_not_checked: false,
        waste_missing: false,
      },
    ],
    same_print: null,
    proposal: null,
    saved: null,
    camera_picture: false,
    can_weigh: false,
    is_demo: false,
  };
  const estimate: ResultFormFacts = {
    ...unknown,
    attempt_id: id(2),
    basis: 'report',
    version: 3,
    said: 'finished',
    end: { ended_by: asOf, earliest_at: asOf, is_seen: true },
    parts: [
      {
        revision_id: id(5),
        model_name: 'Clip',
        part_name: null,
        revision_label: null,
        copies: 4,
        good: null,
        failed: null,
        fit: null,
        asks_fit: false,
      },
    ],
    lines: [
      {
        ...unknown.lines[0],
        spool: {
          spool_id: id(3),
          label: 'Black A',
          code: 'B-01',
          material: 'PLA',
          colour_name: 'Black',
          colour_hex: '#111111',
        },
        channel: 1,
        before_g: '100',
        suggested_g: '24',
        estimate_g: '24',
        origin: 'slicer',
      },
    ],
  };
  const saved = {
    event_id: id(6),
    undo: { kind: 'printer', id: id(7) },
    issues: [],
  } satisfies QuickResult;
  const print: PrintResult = {
    ...saved,
    id: id(2),
    version: 4,
    origin: 'manual',
    state: 'succeeded',
    owner_result: 'good',
    label: 'Clip',
    end: 'ended',
    confirmed_at: asOf,
    started_at: null,
    ended_by: null,
    ended_after: null,
    elapsed_s: null,
    end_seen: false,
    joined_late: false,
    is_demo: false,
    simulated: false,
    removed_at: null,
    printer_id: null,
    plate_id: null,
    planned_run_id: null,
    match: null,
    notes: null,
    has_photo: false,
    contents: [],
    contents_known: false,
    possible_duplicate: false,
    merge_candidates: [],
    waiting_because: null,
    form_is_folded: false,
    usage_confirmed: true,
    settlement_complete: true,
    settlement_number: 1,
    history_grams: null,
    suggested_lines: [],
    usage_lines: [
      {
        spool_id: id(3),
        channel: 1,
        grams: '24',
        provenance: 'slicer',
        after_weigh_in_g: null,
        part_after_unknown: false,
      },
    ],
    undo_id: saved.undo.id,
  };
  const undone: QuickResult = { event_id: id(8), undo: null, issues: [] };
  const queue: QueueItem = {
    event_id: null,
    undo: null,
    issues: [],
    item_id: id(9),
    project_id: id(10),
    run_ids: [id(11)],
    missing_part_ids: [id(12)],
    state: 'waiting',
    reasons: ['Needs slicing'],
    version: 1,
  };
  const forecast: QueueForecast = {
    basis: 'forecast',
    next_run_id: id(11),
    ready: 1,
    waiting: 1,
    rows: [
      {
        item_id: id(9),
        run_id: id(11),
        state: 'ready',
        reasons: [],
        duration_s: 1200,
        starts_at: null,
        estimate_g: '24',
        reserved_g: '29',
      },
      {
        item_id: id(9),
        run_id: null,
        state: 'waiting',
        reasons: ['Needs slicing'],
        duration_s: null,
        starts_at: null,
        estimate_g: null,
        reserved_g: null,
      },
    ],
  };
  const stored: UploadReceipt = {
    stored: true,
    file_id: id(13),
    entry_id: id(14),
    status: 'stored',
    reason: null,
  };
  const refused: UploadReceipt = {
    stored: false,
    file_id: null,
    entry_id: null,
    status: 'turned_down',
    reason: 'The file is empty.',
  };
  const uploads: DropSummary = { saved: 298, refused: 2, pending: 0, review: 1 };
  const home: HomeReads = {
    forecast,
    uploads,
    alerts: { new_count: 2, failures_while_muted: 0, actionable_count: 1, as_of: asOf },
    weigh: { spool: null },
    printer: {
      state: 'status_lost',
      last_known: {
        received_at: asOf,
        progress_pct: null,
        active_channel: null,
        bed_c: null,
        nozzle_c: null,
        finish_at: null,
      },
      printer: null,
      headline: null,
      earlier: [],
      error_code: null,
      last_end: null,
      needs_you: 0,
      needs_you_print: null,
      needs_you_spools: [],
      next_in_plan: null,
      progress_pct: null,
      watching_paused_until: null,
    },
  };
  const warning = {
    kind: 'warning',
    code: 'over',
    field: 'grams',
    message: 'You entered 82 g. We thought 65 g was left.',
    action: 'Do it anyway',
    token: 'example-consent',
  } satisfies Issue;
  const conflict = {
    kind: 'error',
    code: 'changed_elsewhere',
    field: 'lines.2.grams',
    row_id: id(15),
    message: 'The weight changed on another device.',
    action: 'Review changes',
  } satisfies Issue;

  return {
    unknown,
    estimate,
    saved,
    print,
    undone,
    queue,
    forecast,
    stored,
    refused,
    review,
    home,
    warning,
    conflict,
  };
}

export const quickFixtures = makeQuickFixtures();
