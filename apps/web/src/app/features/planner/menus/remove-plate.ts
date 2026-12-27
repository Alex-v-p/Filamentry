import { Injectable, inject } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { SaveActions } from '../../../core/saves/save-actions';
import type { MenuItem } from '../../../shared/ui/surface';
import { ProjectChanges } from '../data/project-changes';
import type { PlanItem } from '../data/read-projects';

/**
 * "Remove from this plan" in the menu of a plate (board K26.7, message K28.10). "What to print"
 * puts it in its menu.
 */
@Injectable({ providedIn: 'root' })
export class RemovePlate {
  private readonly api = inject(ApiClient);

  private readonly changes = inject(ProjectChanges);

  private readonly saves = inject(SaveActions);

  /** Null for a plate that is printing or printed: it isn't in that menu. */
  menuItem(item: PlanItem, plateId: string): MenuItem | null {
    const plate = item.plates.find((one) => one.plate_id === plateId);

    if (!plate || plate.prints.some((print) => !print.is_waiting)) {
      return null;
    }

    return {
      text: 'Remove from this plan',
      icon: 'x',
      danger: true,
      unavailable:
        item.plates.length === 1 ? 'This is the only plate. Stop the project instead.' : undefined,
      run: () => this.remove(item, plateId, plate.name ?? 'Unknown plate'),
    };
  }

  private remove(item: PlanItem, plateId: string, name: string): void {
    void this.saves.run<{ event_id: string }>({
      doing: `removing ${name}`,
      subject: plateId,
      notDone: `${name} isn’t removed.`,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/items/{project_id}/plates/{plate_id}/remove', {
          path: { project_id: item.project_id, plate_id: plateId },
          body: { version: item.version },
          idempotencyKey,
        }),
      done: (removed) => {
        this.changes.changed();

        return {
          text: `${name} removed`,
          undo: removed ? this.undo(name, removed.event_id) : undefined,
        };
      },
      refused: () => this.changes.changed(),
    });
  }

  private undo(name: string, eventId: string) {
    return {
      doing: `putting back ${name}`,
      notDone: 'Couldn’t undo this.',
      send: (idempotencyKey: string) =>
        this.api.post('/api/v1/planner/undo/{event_id}', {
          path: { event_id: eventId },
          idempotencyKey,
        }),
      done: () => this.changes.changed(),
    };
  }
}
