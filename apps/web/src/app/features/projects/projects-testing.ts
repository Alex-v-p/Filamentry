import type { PlanItem } from '../planner/data/read-projects';

/** For the specs of projects. */
export function project(name: string, changes: Partial<PlanItem> = {}): PlanItem {
  return {
    project_id: `project-${name}`,
    version: 3,
    model_id: `model-${name}`,
    model_name: name,
    sets: 1,
    added_at: '2026-01-15T17:00:00Z',
    state: 'open',
    closed_at: null,
    prints_total: 1,
    prints_waiting: 1,
    plates: [],
    progress: { is_printing: false, has_print_to_confirm: false, holds_filament: false },
    ...changes,
  };
}
