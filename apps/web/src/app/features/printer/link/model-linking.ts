/** Linking a print to a model and taking the link back. Neither moves any grams (D6). */
import { Injectable, inject } from '@angular/core';
import { firstValueFrom, map, type Observable } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { ActionOutcome, SaveActions } from '../../../core/saves/save-actions';
import type { SaveOutcome } from '../../../core/saves/save-outcomes';
import { SavedMessages } from '../../../shared/prints/result-form/saved-messages';
import { Toasts } from '../../../shared/ui/toast/toasts';

type AttemptView = components['schemas']['AttemptView'];

export interface Link {
  print: AttemptView;

  name: string;

  /** Null: "It's not in my library". */
  plateId: string | null;

  modelName?: string;

  /** The model of the plate. */
  modelId?: string;
}

export interface LinkEnd {
  /** The result is known, however late. Until then the caller sends nothing else. */
  ended: (worked: boolean) => void;

  /** "Try again" after a refusal, through the caller so that it is busy again. */
  again: () => void;
}

@Injectable({ providedIn: 'root' })
export class ModelLinking {
  private readonly api = inject(ApiClient);

  private readonly actions = inject(SaveActions);

  private readonly messages = inject(SavedMessages);

  private readonly toasts = inject(Toasts);

  async link(asked: Link, end: LinkEnd): Promise<ActionOutcome> {
    const { print, name, plateId, modelName } = asked;
    const doing = `linking ${name}`;
    const notDone = `${name} isn’t linked.`;
    let plannedRunId: string | null;

    // Read before the save, so that every try of it sends the same.
    try {
      plannedRunId = await this.plannedRunOf(asked);
    } catch (error) {
      const why = error instanceof ApiProblem ? ` ${error.detail}` : '';

      this.toasts.error(`${notDone}${why}`, {
        action: { label: 'Try again', run: end.again },
        subject: doing,
      });
      end.ended(false);

      return 'refused';
    }

    const words = plateId ? `${name} linked to ${modelName}` : `${name} isn’t linked to a model`;

    return this.actions.run<AttemptView>({
      doing,
      notDone,
      send: (idempotencyKey) =>
        this.api.put('/api/v1/printer/attempts/{attempt_id}/match', {
          path: { attempt_id: print.id },
          body: {
            version: print.version,
            plate_id: plateId,
            not_in_library: plateId === null,
            not_used: [],
            ...(plannedRunId && { planned_run_id: plannedRunId }),
          },
          idempotencyKey,
        }),
      readStored: (result) => this.stored(print.id, result),
      refusedAction: { label: 'Try again', run: end.again },
      done: (view) => {
        this.messages.withUndo(words, name, view?.undo_id ?? null);
        end.ended(true);
      },
      refused: () => end.ended(false),
    });
  }

  unlink(print: AttemptView, name: string, end: LinkEnd): Promise<ActionOutcome> {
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
      refusedAction: { label: 'Try again', run: end.again },
      done: (view) => {
        this.messages.withUndo(`${name} unlinked`, name, view?.undo_id ?? null);
        end.ended(true);
      },
      refused: () => end.ended(false),
    });
  }

  /** Which planned print the chosen plate is: the server doesn't work that out itself. */
  private async plannedRunOf({ print, plateId, modelId }: Link): Promise<string | null> {
    // Choosing the same plate again must not move the print on to the next copy in the plan.
    const isKept = !!print.planned_run_id && print.match?.plate_id === plateId;

    // An imported print is history from before the app and is never a planned print.
    if (!plateId || !modelId || isKept || print.origin === 'imported') {
      return null;
    }

    const { plates } = await firstValueFrom(
      this.api.get('/api/v1/imports/models/{model_id}/plates', { path: { model_id: modelId } }),
    );

    return plates.find((plate) => plate.plate_id === plateId)?.plan?.plate.planned_run_id ?? null;
  }

  private stored(printId: string, result: SaveOutcome['result']): Observable<AttemptView> {
    const undoId = (result as unknown as { undo_id?: string } | null)?.undo_id ?? null;

    return this.api
      .get('/api/v1/printer/attempts/{attempt_id}', { path: { attempt_id: printId } })
      .pipe(map((view) => ({ ...view, undo_id: undoId })));
  }
}
