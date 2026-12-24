/** "Undo" in a toast about filament: one request that takes back the entries of one step. */
import { Injectable, inject } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { SaveActions } from '../../../core/saves/save-actions';
import { SpoolChanges } from '../forms/spool-changes';

@Injectable({ providedIn: 'root' })
export class UndoFilamentEntry {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly changes = inject(SpoolChanges);

  /** `what` names the step, after "No answer about": "undoing the weighing of Black B". */
  run(what: string, eventId: string, also: readonly string[] = []): void {
    void this.saves.run({
      doing: what,
      notDone: 'Couldn’t undo this.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/filament/undo/{event_id}', {
          path: { event_id: eventId },
          body: { also: [...also] },
          idempotencyKey,
        }),
      done: () => this.changes.changed(),
    });
  }
}
