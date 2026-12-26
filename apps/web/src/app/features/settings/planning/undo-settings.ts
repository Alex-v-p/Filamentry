import { inject } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { SaveActions } from '../../../core/saves/save-actions';

/** "Undo" of a save of this page, of its hours or of its dates. Call in an injection context. */
export function createUndo(): (eventId: string, undone: () => void) => void {
  const api = inject(ApiClient);
  const saves = inject(SaveActions);

  return (eventId, undone) => {
    void saves.run({
      doing: 'undoing your change',
      subject: eventId,
      notDone: 'Couldn’t undo this.',
      send: (idempotencyKey) =>
        api.post('/api/v1/planner/undo/{event_id}', {
          path: { event_id: eventId },
          idempotencyKey,
        }),
      done: undone,
    });
  };
}
