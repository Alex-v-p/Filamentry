/**
 * Undo from the history. A request without an answer is kept with its key and looked up; while it
 * is, the same entry is never sent again.
 */
import { Injectable, inject, signal } from '@angular/core';
import { SavedMessages } from '../../../shared/prints/result-form/saved-messages';
import { map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { TrackedSave } from '../../../core/saves/tracked-save';
import type { UndoneEntry } from '../data/activity-types';

/** Null: only the look-up knows that it worked, and it didn't say which entry it made. */
export type UndoSave = TrackedSave<UndoneEntry | null>;

export interface Undone {
  /** The entry that was undone. */
  undone: string;

  /** The entry that the undo added, when known. */
  added: string | null;
}

@Injectable({ providedIn: 'root' })
export class ActivityUndo {
  private readonly api = inject(ApiClient);

  private readonly prints = inject(SavedMessages);
  private readonly pending = inject(PendingSaves);

  private readonly unanswered = new Map<string, UndoSave>();

  private readonly latest = signal<Undone | null>(null);

  /** The latest undo that worked, also one that was found later by its key. */
  readonly done = this.latest.asReadonly();

  preview(eventId: string) {
    return this.api.get('/api/v1/activity/{event_id}/undo', { path: { event_id: eventId } });
  }

  /** The request for this entry that has no result yet. */
  waitingFor(eventId: string): UndoSave | null {
    return this.unanswered.get(eventId) ?? null;
  }

  start(eventId: string, printStep?: string): UndoSave {
    const waiting = this.unanswered.get(eventId);

    if (waiting) {
      return waiting;
    }

    const save = this.pending.start<UndoneEntry | null>({
      send: (idempotencyKey) =>
        printStep
          ? this.api
              .post('/api/v1/printer/undo', { body: { undo_id: printStep }, idempotencyKey })
              .pipe(map(() => null))
          : this.api.post('/api/v1/activity/{event_id}/undo', {
              path: { event_id: eventId },
              idempotencyKey,
            }),
      readSaved: (result) =>
        of(!printStep && typeof result?.['event_id'] === 'string' ? asUndone(result) : null),
    });

    this.unanswered.set(eventId, save);

    void save.ended.then((end) => {
      this.unanswered.delete(eventId);

      if (end.kind === 'done') {
        if (printStep) this.prints.undone(printStep);
        this.latest.set({ undone: eventId, added: end.saved?.event_id ?? null });
      }
    });

    return save;
  }
}

function asUndone(result: Record<string, unknown>): UndoneEntry {
  return result as unknown as UndoneEntry;
}
