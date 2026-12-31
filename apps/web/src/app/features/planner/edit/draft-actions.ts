/**
 * Stores changes in the draft, each at once (docs/design/D5.md, "There is one draft"). The accepted
 * plan and its reservations stay as they are.
 */
import { Injectable, inject } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions } from '../../../core/saves/save-actions';
import { ProjectChanges } from '../data/project-changes';

export type DraftChange = components['schemas']['DraftUpdate']['changes'][number];

@Injectable({ providedIn: 'root' })
export class DraftActions {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly changes = inject(ProjectChanges);

  /**
   * `what` is named when it isn't saved or nobody answers. With `undo` a toast says `done` and
   * offers to put it back. `notStored` runs when the server refused, for a control that shows the
   * new choice already.
   */
  change(
    change: DraftChange,
    what: string,
    after?: { done: string; undo: DraftChange },
    notStored?: () => void,
  ): void {
    const notDone = `${what} isn’t saved.`;

    void this.saves.run({
      doing: `saving ${what}`,
      notDone,
      send: (idempotencyKey) => this.send(change, idempotencyKey),
      done: () => {
        this.changes.changed();

        if (after) {
          return {
            text: after.done,
            undo: {
              doing: `putting back ${what}`,
              notDone: 'Couldn’t undo this.',
              send: (idempotencyKey: string) => this.send(after.undo, idempotencyKey),
              done: () => this.changes.changed(),
            },
          };
        }

        return;
      },
      refused: (problem) => {
        notStored?.();
        this.changes.refused(problem, notDone, what);
      },
    });
  }

  /** `done` runs when it worked, also when only the look-up found that out. */
  discard(done: () => void): void {
    void this.saves.run<components['schemas']['DraftDiscarded'] | null>({
      doing: 'discarding your changes',
      notDone: 'Your changes aren’t discarded.',
      send: (idempotencyKey) => this.api.post('/api/v1/planner/draft/discard', { idempotencyKey }),
      done: (discarded) => {
        this.changes.changed();
        done();

        const eventId = discarded?.event_id;

        return {
          text: 'Changes discarded',
          undo: eventId ? this.undo(eventId) : undefined,
        };
      },
      refused: () => this.changes.changed(),
    });
  }

  private undo(eventId: string) {
    return {
      doing: 'putting your changes back',
      notDone: 'Couldn’t undo this.',
      send: (idempotencyKey: string) =>
        this.api.post('/api/v1/planner/undo/{event_id}', {
          path: { event_id: eventId },
          idempotencyKey,
        }),
      done: () => this.changes.changed(),
    };
  }

  private send(change: DraftChange, idempotencyKey: string) {
    return this.api.patch('/api/v1/planner/draft', {
      body: { changes: [change] },
      idempotencyKey,
    });
  }
}
