/** The messages after a save, each with Undo (D6, "Messages"). */
import { Injectable, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { SaveActions } from '../../../core/saves/save-actions';
import { Toasts } from '../../ui/toast';
import type { AttemptView } from './api-types';
import { SavedMessageInput, savedMessage } from './words';

@Injectable({ providedIn: 'root' })
export class SavedMessages {
  private readonly api = inject(ApiClient);

  private readonly actions = inject(SaveActions);

  private readonly toasts = inject(Toasts);

  /** Rises when an Undo or a merge changed prints: an open page reads them again. */
  readonly revision = signal(0);

  private readonly savedPrint = signal<AttemptView | null>(null);

  readonly lastSaved = this.savedPrint.asReadonly();

  saved(input: SavedMessageInput): void {
    this.savedPrint.set(input.view);
    this.withUndo(savedMessage(input), input.name, input.view.undo_id ?? null);
  }

  withUndo(text: string, name: string, undoId: string | null): void {
    this.toasts.success(text, {
      action: undoId ? { label: 'Undo', run: () => void this.undo(name, undoId) } : undefined,
    });
  }

  private undo(name: string, undoId: string): Promise<unknown> {
    return this.actions.run({
      doing: `undoing ${name}`,
      notDone: 'Couldn’t undo this.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/printer/undo', { body: { undo_id: undoId }, idempotencyKey }),
      done: () => this.revision.update((count) => count + 1),
    });
  }
}
