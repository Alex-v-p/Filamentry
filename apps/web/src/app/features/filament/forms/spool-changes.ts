/**
 * What every form and action about one spool does after a save: tell the pages to read again, and
 * find the entry in Activity that Undo takes back.
 */
import { Injectable, inject, signal } from '@angular/core';
import { Observable, catchError, firstValueFrom, map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions, SaveAction } from '../../../core/saves/save-actions';
import { Toasts } from '../../../shared/ui/toast';
import { FilamentStore } from '../data/filament-store';

export type UndoResult = components['schemas']['filamentry__filament__schemas_actions__UndoResult'];

/** The entries of Activity that the forms of this folder write. */
export type SpoolEntry =
  'ledger.adjusted' | 'spool.tare_corrected' | 'spool.amount_estimated' | 'spool.weighed';

@Injectable({ providedIn: 'root' })
export class SpoolChanges {
  private readonly api = inject(ApiClient);

  private readonly store = inject(FilamentStore);

  private readonly saveActions = inject(SaveActions);

  private readonly toasts = inject(Toasts);

  private readonly count = signal(0);

  /** Rises with every saved change. */
  readonly revision = this.count.asReadonly();

  changed(): void {
    this.count.update((count) => count + 1);
    this.store.reload();
  }

  /** The newest entry of one of these kinds about the spool; null when it can't be read. */
  latestEntry(spoolId: string, actions: readonly SpoolEntry[]): Observable<string | null> {
    return this.api
      .get('/api/v1/activity', { query: { item_id: [spoolId], action: [...actions], limit: 1 } })
      .pipe(
        map((page) => page.items[0]?.id ?? null),
        catchError(() => of(null)),
      );
  }

  /**
   * "Saved" with Undo. `savedEventId` is the entry that the save itself named; without it the
   * newest entry of these kinds is looked up.
   */
  async announce(
    text: string,
    spoolId: string,
    actions: readonly SpoolEntry[],
    savedEventId?: string,
  ): Promise<void> {
    const eventId = savedEventId ?? (await firstValueFrom(this.latestEntry(spoolId, actions)));

    this.toasts.success(text, {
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
        this.changed();

        const text = done?.(result as UndoResult | null);

        return text ? { text } : undefined;
      },
    };
  }
}
