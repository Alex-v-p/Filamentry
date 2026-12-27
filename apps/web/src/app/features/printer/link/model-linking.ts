/** Linking a print to a model and taking the link back. Neither moves any grams (D6). */
import { Injectable, inject } from '@angular/core';
import { map, type Observable } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ActionOutcome, SaveActions } from '../../../core/saves/save-actions';
import type { SaveOutcome } from '../../../core/saves/save-outcomes';
import { SavedMessages } from '../../../shared/prints/result-form/saved-messages';

type AttemptView = components['schemas']['AttemptView'];

export interface Link {
  print: AttemptView;

  name: string;

  /** Null: "It's not in my library". */
  plateId: string | null;

  modelName?: string;
}

@Injectable({ providedIn: 'root' })
export class ModelLinking {
  private readonly api = inject(ApiClient);

  private readonly actions = inject(SaveActions);

  private readonly messages = inject(SavedMessages);

  link({ print, name, plateId, modelName }: Link, done: () => void): Promise<ActionOutcome> {
    const words = plateId ? `${name} linked to ${modelName}` : `${name} isn’t linked to a model`;

    return this.actions.run<AttemptView>({
      doing: `linking ${name}`,
      notDone: `${name} isn’t linked.`,
      send: (idempotencyKey) =>
        this.api.put('/api/v1/printer/attempts/{attempt_id}/match', {
          path: { attempt_id: print.id },
          body: {
            version: print.version,
            plate_id: plateId,
            not_in_library: plateId === null,
            not_used: [],
          },
          idempotencyKey,
        }),
      readStored: (result) => this.stored(print.id, result),
      done: (view) => {
        this.messages.withUndo(words, name, view?.undo_id ?? null);
        done();
      },
      refused: () => done(),
    });
  }

  unlink(print: AttemptView, name: string, done: () => void): Promise<ActionOutcome> {
    return this.actions.run<AttemptView>({
      doing: `unlinking ${name}`,
      notDone: `${name} is still linked.`,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/printer/attempts/{attempt_id}/match/undo', {
          path: { attempt_id: print.id },
          body: { version: print.version },
          idempotencyKey,
        }),
      readStored: (result) => this.stored(print.id, result),
      done: (view) => {
        this.messages.withUndo(`${name} unlinked`, name, view?.undo_id ?? null);
        done();
      },
      refused: () => done(),
    });
  }

  private stored(printId: string, result: SaveOutcome['result']): Observable<AttemptView> {
    const undoId = (result as unknown as { undo_id?: string } | null)?.undo_id ?? null;

    return this.api
      .get('/api/v1/printer/attempts/{attempt_id}', { path: { attempt_id: printId } })
      .pipe(map((view) => ({ ...view, undo_id: undoId })));
  }
}
