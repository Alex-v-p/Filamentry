/**
 * A change of a tag, name, collection or saved search from a menu or a dialog that asks nothing
 * more: the message, Undo, and telling the lists to read again.
 */
import { Injectable, inject, signal } from '@angular/core';
import { Observable, catchError, of, throwError } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { SaveAction, SaveActions } from '../../../core/saves/save-actions';
import { Toasts } from '../../../shared/ui/toast';
import { LibraryStore } from '../data/library-store';

export type Change = components['schemas']['Change'];

const FINAL_REFUSALS = new Set(['cannot_be_undone', 'planned', 'printing_now']);

export interface LibraryChange {
  /** After "No answer about": "deleting the tag tools". */
  doing: string;

  /** "The tags weren’t merged." The reason follows it. */
  notDone: string;

  send: (idempotencyKey: string) => Observable<Change>;

  /** The message once it worked. */
  text: (change: Change) => string;

  /** Instead of Undo, such as "Open" for a new saved search. */
  action?: { label: string; run: (change: Change) => void };
}

@Injectable({ providedIn: 'root' })
export class LibraryChanges {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly toasts = inject(Toasts);

  private readonly store = inject(LibraryStore);

  private readonly revisionState = signal(0);

  /** Rises with every change, for pages that read their own lists. */
  readonly revision = this.revisionState.asReadonly();

  private readonly goneState = signal<readonly string[]>([]);

  /** Models that a change found archived or deleted meanwhile. */
  readonly gone = this.goneState.asReadonly();

  markGone(modelIds: readonly string[]): void {
    this.goneState.set(modelIds);
  }

  createCollection(name: string, idempotencyKey: string): Observable<Change> {
    return this.api.post('/api/v1/library/collections', { body: { name }, idempotencyKey });
  }

  run(change: LibraryChange): void {
    void this.saves.run<Change>({
      doing: change.doing,
      notDone: change.notDone,
      send: change.send,
      readStored: (result) => of(result as unknown as Change),
      done: (answer) => {
        if (answer) {
          this.report(answer, change);
        } else {
          this.changed();
        }
      },
    });
  }

  /** Also for the answer of a form that saved. Without an entry nothing changed: no message. */
  report(answer: Change, { text, action }: Pick<LibraryChange, 'text' | 'action'>): void {
    this.changed();

    const eventId = answer.event_id;

    if (!eventId) {
      return;
    }

    this.toasts.success(text(answer), {
      action: action
        ? { label: action.label, run: () => action.run(answer) }
        : { label: 'Undo', run: () => this.undo(eventId) },
    });
  }

  /** Puts back what one entry of the history changed. */
  undo(eventId: string): void {
    void this.saves.run(this.undoAction(eventId));
  }

  /** Every try of one action at once, all or nothing. */
  undoSeveral(eventIds: readonly string[]): void {
    void this.saves.run(
      this.undoRequest(eventIds.join(), (idempotencyKey) =>
        this.api.post('/api/v1/library/undo', {
          body: { event_ids: [...eventIds] },
          idempotencyKey,
        }),
      ),
    );
  }

  /** `undone` also puts back what the page itself changed, such as filters it took off. */
  undoAction(eventId: string, undone?: () => void): SaveAction<unknown> {
    return this.undoRequest(
      eventId,
      (idempotencyKey) =>
        this.api.post('/api/v1/library/undo/{event_id}', {
          path: { event_id: eventId },
          idempotencyKey,
        }),
      undone,
    );
  }

  private undoRequest(
    undoing: string,
    send: (idempotencyKey: string) => Observable<unknown>,
    undone?: () => void,
  ): SaveAction<unknown> {
    return {
      doing: 'undoing the change',
      subject: `undo ${undoing}`,
      notDone: 'Couldn’t undo this.',
      send: (idempotencyKey) =>
        send(idempotencyKey).pipe(catchError((error) => this.finalRefusal(error))),
      done: (answer) => {
        if (answer instanceof ApiProblem) {
          this.toasts.error(`Couldn’t undo this. ${answer.detail}`);
          return;
        }

        undone?.();
        this.changed();
        // Often nothing on the page shows it (board P8.3).
        this.toasts.success('Undone');
      },
    };
  }

  /**
   * Something changed since, or a model may not be archived again now, so trying again can't work.
   * Handled here because the shared message would offer "Try again"; "Open Activity" (flows/D0) and
   * the planner have no page yet.
   */
  private finalRefusal(error: unknown): Observable<ApiProblem> {
    const problem = ApiProblem.from(error);

    return FINAL_REFUSALS.has(problem.code) ? of(problem) : throwError(() => error);
  }

  changed(): void {
    this.revisionState.update((revision) => revision + 1);
    this.store.refresh();
  }
}
