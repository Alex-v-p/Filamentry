/**
 * What every form and action about one spool does after a save: tell the pages to read again, and
 * offer Undo for the entry that the save named.
 */
import { Injectable, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions, SaveAction } from '../../../core/saves/save-actions';
import { Toasts } from '../../../shared/ui/toast';
import { FilamentStore } from '../data/filament-store';

export type UndoResult = components['schemas']['filamentry__filament__schemas_actions__UndoResult'];

@Injectable({ providedIn: 'root' })
export class SpoolChanges {
  private readonly api = inject(ApiClient);

  private readonly store = inject(FilamentStore);

  private readonly saveActions = inject(SaveActions);

  private readonly toasts = inject(Toasts);

  private readonly count = signal(0);

  readonly added = signal<
    | (Pick<components['schemas']['SpoolView'], 'id' | 'code' | 'label'> & {
        event_id?: string | null;
      })
    | null
  >(null);

  /** Rises with every saved change. */
  readonly revision = this.count.asReadonly();

  changed(): void {
    this.count.update((count) => count + 1);
    this.store.reload();
  }

  /** "Saved", with Undo when the save named its entry of Activity. */
  announce(text: string, eventId: string | null | undefined, printLabel?: () => void): void {
    this.toasts.success(text, {
      secondary: printLabel ? { label: 'Print a label', run: printLabel } : undefined,
      action: eventId
        ? { label: 'Undo', run: () => void this.saveActions.run(this.undo(eventId, text)) }
        : undefined,
    });
  }

  /** `what` names it for "No answer about undoing …". `done` says what the undo did, if anything. */
  undo(
    eventId: string,
    what: string,
    done?: (result: UndoResult | null) => string | null,
  ): SaveAction<unknown> {
    return {
      doing: `undoing “${what}”`,
      subject: `undo ${eventId}`,
      notDone: 'Couldn’t undo this.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/filament/undo/{event_id}', {
          path: { event_id: eventId },
          body: { also: [] },
          idempotencyKey,
        }),
      done: (result) => {
        if (this.added()?.event_id === eventId) {
          this.added.set(null);
        }
        this.changed();

        const text = done?.(result as UndoResult | null);

        return text ? { text } : undefined;
      },
    };
  }
}
