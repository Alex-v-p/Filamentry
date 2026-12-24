/** What follows a stored weighing: the message with Undo, and the next spool to weigh. */
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, map, of, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { Surfaces } from '../../../shared/ui/surface';
import { ToastAction, Toasts } from '../../../shared/ui/toast';
import { FilamentStore } from '../data/filament-store';
import type { SpoolRef, WeighResult } from '../data/filament-types';
import { openEmptyWeightDialog } from '../forms/empty-weight-dialog';
import { UndoFilamentEntry } from './undo-entry';
import { savedMessage } from './weigh-messages';

@Injectable({ providedIn: 'root' })
export class AfterWeighing {
  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly store = inject(FilamentStore);

  private readonly undo = inject(UndoFilamentEntry);

  /** `typed` is the weight as it was typed, for a weighing that waits for the empty weight. */
  tell(result: WeighResult, typed: string): void {
    const message = savedMessage(result, typed.trim());
    const action = message.asksEmptyWeight
      ? { label: 'Enter it', run: () => this.enterEmptyWeight(result.spool.id) }
      : this.undoAction(result);

    this.toasts.success(message.text, { action });
  }

  /**
   * For "Save and weigh next": gives the next spool, or null when there is none, and says which of
   * the two it was. `weighed` are the spools weighed since the drawer opened.
   */
  next(result: WeighResult, weighed: readonly string[]): Observable<SpoolRef | null> {
    const action = this.undoAction(result);

    return this.api.get('/api/v1/filament/weigh/next', { query: { not: [...weighed] } }).pipe(
      switchMap(({ spool }) => {
        if (spool) {
          this.toasts.success(`Saved. Next: ${spool.label}`, { action });

          return of(spool);
        }

        return this.api.get('/api/v1/filament', { query: { needs: true } }).pipe(
          map(({ total }) => {
            this.toasts.success(total > 0 ? 'Weights saved' : 'All spools weighed', { action });

            return null;
          }),
        );
      }),
      // The weighing is stored; only the next spool isn't known.
      catchError(() => {
        this.tell(result, '');

        return of(null);
      }),
    );
  }

  private undoAction(result: WeighResult): ToastAction {
    const what = `undoing the weighing of ${result.spool.label}`;

    return { label: 'Undo', run: () => this.undo.run(what, result.event_id) };
  }

  private enterEmptyWeight(spoolId: string): void {
    void openEmptyWeightDialog(this.surfaces, { spoolId }).closed.then((changed) => {
      if (changed) {
        this.store.reload();
      }
    });
  }
}
