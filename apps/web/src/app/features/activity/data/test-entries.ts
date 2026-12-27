/** Synthetic entries for the specs of the Activity page. */
import type { DaysAnswer, Entry, Group, UndoState } from './activity-types';

export function undo(changes: Partial<UndoState> = {}): UndoState {
  return {
    availability: 'possible',
    reason: null,
    by_event_id: null,
    by_occurred_at: null,
    by_measured_at: null,
    newer_changes: {},
    ...changes,
  };
}

export function entry(changes: Partial<Entry> = {}): Entry {
  return {
    id: 'entry-1',
    occurred_at: '2026-01-15T16:48:00Z',
    recorded_at: '2026-01-15T16:48:00Z',
    actor_type: 'owner',
    actor_name: 'owner',
    action: 'model.updated',
    topic: 'models',
    target_type: 'model',
    target_id: 'model-1',
    target_label: 'Desk grommet',
    items: [],
    outcome: 'succeeded',
    result: 'succeeded',
    sentence: [{ type: 'text', text: 'Renamed Desk grommet' }],
    detail: [],
    summary: 'Renamed Desk grommet',
    facts: {},
    changes: {},
    source: null,
    sample: false,
    ai: null,
    correlation_id: null,
    corrects_event_id: null,
    corrected_by_event_id: null,
    corrected_count: null,
    is_waiting: false,
    undoes_event_id: null,
    undo: undo(),
    ...changes,
  };
}

export function group(steps: Entry[], changes: Partial<Group> = {}): Group {
  return {
    correlation_id: null,
    occurred_at: steps.at(-1)!.occurred_at,
    steps,
    step_count: steps.length,
    sample: false,
    ...changes,
  };
}

export function daysAnswer(groups: Group[], changes: Partial<DaysAnswer> = {}): DaysAnswer {
  return {
    days: groups.length ? [{ day: '2026-01-15', groups }] : [],
    older: null,
    totals: {
      total: groups.length,
      sample_total: 0,
      oldest_at: groups.at(-1)?.occurred_at ?? null,
      newest_recorded_at: groups[0]?.steps.at(-1)?.recorded_at ?? null,
    },
    ...changes,
  };
}
