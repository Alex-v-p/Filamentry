/** Changes without a form: from a menu, a button or a card. Each is one request with its own key. */
import { Injectable, inject } from '@angular/core';
import { Observable, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveAction, SaveActions } from '../../../core/saves/save-actions';
import { Toasts } from '../../../shared/ui/toast';

export type Done = components['schemas']['Done'];

export interface ModelChange {
  /** After "No answer about": "removing the tag". */
  doing: string;

  /** "The tag isn’t removed." */
  notDone: string;

  send: (idempotencyKey: string) => Observable<Done>;

  /** "Added “pyramid”" */
  done: string;

  /** What shows at once, before the server answers. A refusal reads the page again. */
  show?: () => void;

  /** Instead of the undo of the library, such as putting a model back from the archive. */
  undo?: SaveAction<unknown>;

  about?: HTMLElement;
}

@Injectable({ providedIn: 'root' })
export class ModelSaves {
  private readonly api = inject(ApiClient);

  private readonly actions = inject(SaveActions);

  private readonly toasts = inject(Toasts);

  /** `reload` reads the page again, after it worked and after a refusal. */
  run(change: ModelChange, reload: () => void): Promise<'done' | 'refused' | 'no_answer'> {
    return this.actions.run<Done>({
      doing: change.doing,
      notDone: change.notDone,
      about: change.about,
      send: (idempotencyKey) => {
        change.show?.();

        return change.send(idempotencyKey);
      },
      readStored: (result) => of(result as unknown as Done),
      refused: () => reload(),
      done: (result) => {
        reload();

        return { text: change.done, undo: change.undo ?? this.undoOf(result, reload) };
      },
    });
  }

  /** The message of a form that was saved, with Undo when the server offers one. */
  saved(done: Done | null, text: string, reload: () => void): void {
    reload();

    const undo = this.undoOf(done, reload);

    this.toasts.success(text, {
      action: undo && { label: 'Undo', run: () => void this.actions.run(undo) },
    });
  }

  /** After "Use the other" in a form: the values of the other device stay. */
  keptOther(reload: () => void): void {
    reload();
    this.toasts.success('Kept the value from the other device');
  }

  private undoOf(result: Done | null, reload: () => void): SaveAction<unknown> | undefined {
    const eventId = result?.event_id;

    if (!eventId) {
      return undefined;
    }

    return {
      doing: 'the undo',
      notDone: 'Couldn’t undo this.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/library/undo/{event_id}', {
          path: { event_id: eventId },
          idempotencyKey,
        }),
      readStored: (stored) => of(stored),
      done: () => {
        reload();

        return { text: 'Undone' };
      },
    };
  }
}
