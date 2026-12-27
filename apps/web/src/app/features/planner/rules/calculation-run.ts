import { DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { EMPTY, Observable, Subscription, catchError, exhaustMap, timer } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions } from '../../../core/saves/save-actions';
import { Toasts } from '../../../shared/ui/toast';
import { plannerLinks } from '../data/planner-links';
import { CALCULATION_POLL_MS } from '../data/planner-store';

export type CalculationView = components['schemas']['CalculationView'];

/**
 * One calculation of the server, from the request to its outcome. Provide it on the page. Leaving
 * the page doesn't stop the calculation; only Cancel does. A new plan opens its proposal.
 */
@Injectable()
export class CalculationRun {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly saves = inject(SaveActions);

  private readonly toasts = inject(Toasts);

  private polling: Subscription | null = null;

  readonly view = signal<CalculationView | null>(null);

  private readonly asking = signal(false);

  readonly busy = computed(() => this.asking() || isBusy(this.view()));

  constructor() {
    inject(DestroyRef).onDestroy(() => this.polling?.unsubscribe());
  }

  start(send: (idempotencyKey: string) => Observable<CalculationView>): void {
    if (this.busy()) {
      return;
    }

    this.asking.set(true);
    this.view.set(null);

    void this.saves
      .run<CalculationView>({
        doing: 'starting the calculation',
        notDone: 'The calculation didn’t start.',
        send,
        done: (view) => {
          this.asking.set(false);

          if (view) {
            this.follow(view);
          }
        },
        refused: () => this.asking.set(false),
      })
      .then((outcome) => {
        if (outcome === 'no_answer') {
          this.asking.set(false);
        }
      });
  }

  cancel(): void {
    const view = this.view();

    if (!view) {
      return;
    }

    void this.saves.run<CalculationView>({
      doing: 'cancelling the calculation',
      notDone: 'The calculation isn’t cancelled.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/calculations/{calculation_id}/cancel', {
          path: { calculation_id: view.calculation_id },
          idempotencyKey,
        }),
      done: (cancelled) => {
        this.polling?.unsubscribe();
        this.view.set(cancelled);

        return { text: 'Stopped. Your plan is unchanged' };
      },
    });
  }

  /** "Look longer": the same calculation with five minutes. */
  lookLonger(): void {
    const view = this.view();

    if (view) {
      this.start((idempotencyKey) =>
        this.api.post('/api/v1/planner/calculations/{calculation_id}/longer', {
          path: { calculation_id: view.calculation_id },
          idempotencyKey,
        }),
      );
    }
  }

  private follow(view: CalculationView): void {
    this.polling?.unsubscribe();
    this.show(view);

    if (!isBusy(view)) {
      return;
    }

    this.polling = timer(CALCULATION_POLL_MS, CALCULATION_POLL_MS)
      .pipe(
        // A missed answer is asked again the next second.
        exhaustMap(() => this.read(this.view()!.calculation_id).pipe(catchError(() => EMPTY))),
      )
      .subscribe((latest) => this.show(latest));
  }

  private read(calculationId: string): Observable<CalculationView> {
    return this.api.get('/api/v1/planner/calculations/{calculation_id}', {
      path: { calculation_id: calculationId },
    });
  }

  private show(view: CalculationView): void {
    this.view.set(view);

    if (view.state === 'replaced' && view.replaced_by) {
      this.polling?.unsubscribe();
      this.read(view.replaced_by).subscribe((next) => this.follow(next));

      return;
    }

    if (isBusy(view)) {
      return;
    }

    this.polling?.unsubscribe();

    if (view.kind !== 'nights' && view.outcome === 'new_plan' && view.proposal_id) {
      if (view.no_plan === null) {
        void this.router.navigateByUrl(plannerLinks.proposal(view.proposal_id));
      }
    } else if (view.outcome === 'same_as_accepted' && view.draft_was_saved) {
      this.toasts.success('Your changes are saved.');
    }
  }
}

function isBusy(view: CalculationView | null): boolean {
  return view?.state === 'waiting' || view?.state === 'running';
}
