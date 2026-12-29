/** What follows a stored weighing: the message with Undo, and the next spool to weigh. */
import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, catchError, map, of, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { Surfaces } from '../../../shared/ui/surface';
import { ToastAction, Toasts } from '../../../shared/ui/toast';
import { filamentLinks } from '../data/filament-links';
import type { SpoolRef, WeighResult } from '../data/filament-types';
import { openEmptyWeightDialog } from '../forms/empty-weight-dialog';
import { ApplyMeasurement, usageOffer } from './apply-reading';
import { UndoFilamentEntry } from './undo-entry';
import { savedMessage } from './weigh-messages';

@Injectable({ providedIn: 'root' })
export class AfterWeighing {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly apply = inject(ApplyMeasurement);

  private readonly undo = inject(UndoFilamentEntry);

  /** `typed` is the weight as it was typed, for a weighing that waits for the empty weight. */
  tell(result: WeighResult, typed: string): void {
    const message = savedMessage(result, typed.trim());
    let action = this.undoAction(result);

    const offer = usageOffer(result);
    if (offer) {
      action = { label: `Use ${offer.grams}`, run: () => void this.apply.use(offer) };
      this.toasts.success(`${message.text} · ${offer.name}`, { action });
      return;
    }

    if (message.asksEmptyWeight) {
      action = { label: 'Enter it', run: () => this.enterEmptyWeight(result.spool.id) };
    } else if (message.offersNewPlan) {
      action = { label: 'Make a new plan', run: () => this.makeNewPlan() };
    }

    this.toasts.success(message.text, { action });
  }

  /**
   * For "Save and weigh next": gives the next spool, or null when there is none, and says which of
   * the two it was. `weighed` are the spools weighed since the drawer opened, `typed` is as in
   * `tell`.
   */
  next(
    result: WeighResult,
    typed: string,
    weighed: readonly string[],
  ): Observable<SpoolRef | null> {
    const action = this.undoAction(result);
    const next = this.api.get('/api/v1/filament/weigh/next', { query: { not: [...weighed] } });

    return withAnswerLimit(next).pipe(
      switchMap(({ spool }) => {
        // A weighing that waits for the empty weight says so, also on the way to the next spool.
        if (result.not_counted || usageOffer(result)) {
          this.tell(result, typed);

          return of(spool);
        }

        if (spool) {
          this.toasts.success(`Saved. Next: ${spool.label}`, { action });

          return of(spool);
        }

        const waiting = this.api.get('/api/v1/filament', { query: { needs: true } });

        return withAnswerLimit(waiting).pipe(
          map(({ total }) => {
            this.toasts.success(total > 0 ? 'Weights saved' : 'All spools weighed', { action });

            return null;
          }),
        );
      }),
      // The weighing is stored; only the next spool isn't known.
      catchError(() => {
        this.tell(result, typed);

        return of(null);
      }),
    );
  }

  private undoAction(result: WeighResult): ToastAction {
    const what = `undoing the weighing of ${result.spool.label}`;

    return { label: 'Undo', run: () => this.undo.run(what, result.event_id) };
  }

  private makeNewPlan(): void {
    void this.router.navigateByUrl(filamentLinks.newPlan);
  }

  private enterEmptyWeight(spoolId: string): void {
    openEmptyWeightDialog(this.surfaces, { spoolId });
  }
}
