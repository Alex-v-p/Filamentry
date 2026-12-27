/**
 * What the draft says about single plates. The table shows the accepted plan, but the menu of a
 * row follows the plan plus the draft (D5).
 */
import type { components } from '../../../core/api/generated/api';
import type { ServerRow } from '../plates/plate-row';

export type DraftView = components['schemas']['DraftView'];

export interface DraftWishes {
  /** By run id. A null place: the pin is taken away. */
  pins: ReadonlyMap<string, number | null>;
  /** By run id. */
  leftOut: ReadonlyMap<string, boolean>;
  /** By `againKey`. */
  again: ReadonlyMap<string, number>;
}

export const NO_WISHES: DraftWishes = { pins: new Map(), leftOut: new Map(), again: new Map() };

export function againKey(projectId: string, plateId: string): string {
  return `${projectId}/${plateId}`;
}

export function draftWishes(view: DraftView): DraftWishes {
  const pins = new Map<string, number | null>();
  const leftOut = new Map<string, boolean>();
  const again = new Map<string, number>();

  for (const { change, is_used: isUsed } of view.changes) {
    if (!isUsed) {
      continue;
    }

    switch (change.kind) {
      case 'pin':
        pins.set(change.run_id, change.place);
        break;

      case 'left_out':
        leftOut.set(change.run_id, change.is_left_out);
        break;

      case 'print_again':
        again.set(againKey(change.project_id, change.plate_id), change.times);
        break;
    }
  }

  return { pins, leftOut, again };
}

/** The place a plate is pinned to, with the draft; null: not pinned. */
export function pinOf(row: ServerRow, wishes: DraftWishes): number | null {
  const wished = wishes.pins.get(row.plate.run_id);

  if (wished !== undefined) {
    return wished;
  }

  return row.is_pinned ? row.place : null;
}
