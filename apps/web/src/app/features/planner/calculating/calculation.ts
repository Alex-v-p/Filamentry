import { DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, Subscription, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions } from '../../../core/saves/save-actions';
import { Toasts } from '../../../shared/ui/toast';
import { plannerLinks } from '../data/planner-links';
import { CALCULATION_POLL_MS } from '../data/planner-store';

export type CalculationView = components['schemas']['CalculationView'];

export type CalculationRequest = components['schemas']['CalculationRequest'];

// Under this no panel is shown: the button that asked is busy, then the result shows.
const PANEL_AFTER_MS = 1_000;

/**
 * One calculation of a proposal, from asking for it to its end. Provide it on the page. A new plan
 * opens its own page; every other end stays in `ended` for the page to say.
 *
 * Leaving the page doesn't stop the calculation on the server, only `cancel` does.
 */
@Injectable()
export class PlanCalculation {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly saves = inject(SaveActions);

  private readonly toasts = inject(Toasts);

  private readonly current = signal<CalculationView | null>(null);

  private readonly starting = signal(false);

  private readonly slow = signal(false);

  private poll: ReturnType<typeof setTimeout> | undefined;

  private panelTimer: ReturnType<typeof setTimeout> | undefined;

  private request: Subscription | null = null;

  private isDestroyed = false;

  /** A calculation is asked for or runs: buttons that would ask for another one are busy. */
  readonly busy = computed(() => this.starting() || isBusy(this.current()));

  /** The one to draw "Looking for the best plan" for, after a second. */
  readonly running = computed(() => {
    const view = this.current();

    return this.slow() && view && isBusy(view) ? view : null;
  });

  /** How it ended, when no page of a new plan was opened. */
  readonly ended = computed(() => {
    const view = this.current();

    return view && !isBusy(view) ? view : null;
  });

  constructor() {
    inject(DestroyRef).onDestroy(() => {
      this.isDestroyed = true;
      this.stopWaiting();
    });
  }

  start(request: CalculationRequest): void {
    this.ask((idempotencyKey) =>
      this.api.post('/api/v1/planner/calculations', { body: request, idempotencyKey }),
    );
  }

  lookLonger(): void {
    const id = this.current()?.calculation_id;

    if (id) {
      this.ask((idempotencyKey) =>
        this.api.post('/api/v1/planner/calculations/{calculation_id}/longer', {
          path: { calculation_id: id },
          idempotencyKey,
        }),
      );
    }
  }

  cancel(): void {
    const id = this.current()?.calculation_id;

    if (!id) {
      return;
    }

    void this.saves.run<CalculationView>({
      doing: 'cancelling the calculation',
      notDone: 'The calculation isn’t cancelled.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/calculations/{calculation_id}/cancel', {
          path: { calculation_id: id },
          idempotencyKey,
        }),
      readStored: (result) => of(result as unknown as CalculationView),
      done: (view) => {
        if (view) {
          this.follow(view);
        }
      },
    });
  }

  /** Forgets the last end, such as when another proposal is opened. */
  dismiss(): void {
    this.stopWaiting();
    this.current.set(null);
    this.starting.set(false);
  }

  private ask(send: (idempotencyKey: string) => Observable<CalculationView>): void {
    if (this.busy()) {
      return;
    }

    this.dismiss();
    this.starting.set(true);

    void this.saves.run<CalculationView>({
      doing: 'calculating the plan',
      notDone: 'Calculating didn’t start.',
      send,
      readStored: (result) => of(result as unknown as CalculationView),
      done: (view) => {
        this.starting.set(false);

        if (view && !this.isDestroyed) {
          this.panelTimer = setTimeout(() => this.slow.set(true), PANEL_AFTER_MS);
          this.follow(view);
        }
      },
      refused: () => this.starting.set(false),
    });
  }

  private follow(view: CalculationView): void {
    // The newer one goes on in its place: still busy, and drawn like before.
    if (view.state === 'replaced' && view.replaced_by) {
      this.current.set({ ...view, state: 'waiting', calculation_id: view.replaced_by });
      this.pollAgain(view.replaced_by);
      return;
    }

    this.current.set(view);

    if (isBusy(view)) {
      this.pollAgain(view.calculation_id);
      return;
    }

    this.stopWaiting();

    if (view.state === 'cancelled') {
      this.current.set(null);
      this.toasts.success('Calculation cancelled');
    } else if (view.outcome === 'new_plan' && view.proposal_id) {
      this.current.set(null);
      void this.router.navigateByUrl(plannerLinks.proposal(view.proposal_id));
    }
  }

  private pollAgain(calculationId: string): void {
    clearTimeout(this.poll);
    this.request?.unsubscribe();

    if (this.isDestroyed) {
      return;
    }

    this.poll = setTimeout(() => {
      this.request = this.api
        .get('/api/v1/planner/calculations/{calculation_id}', {
          path: { calculation_id: calculationId },
        })
        .subscribe({
          next: (view) => this.follow(view),
          // Asking changes nothing, so it is simply asked again.
          error: () => this.pollAgain(calculationId),
        });
    }, CALCULATION_POLL_MS);
  }

  private stopWaiting(): void {
    clearTimeout(this.poll);
    clearTimeout(this.panelTimer);
    this.request?.unsubscribe();
    this.slow.set(false);
  }
}

function isBusy(view: CalculationView | null): boolean {
  return view?.state === 'waiting' || view?.state === 'running';
}
