import { DestroyRef, Injectable, effect, inject, signal, untracked } from '@angular/core';
import { Router } from '@angular/router';
import { Subscription } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { SaveActions } from '../../../core/saves/save-actions';
import { Toasts } from '../../../shared/ui/toast';
import { calculationNotice, type Notice } from '../text/calculation-text';
import { AskedCalculations } from './asked-calculations';
import type { CalculationView, CauseCode } from './page-types';
import { plannerLinks } from './planner-links';
import { CALCULATION_POLL_MS } from './planner-store';

/** One calculation at a time, asked for from the planner page. Provide it on the page. */
@Injectable()
export class PlanCalculation {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly saves = inject(SaveActions);

  private readonly toasts = inject(Toasts);

  private readonly asked = inject(AskedCalculations);

  /** While it is waiting or running. */
  readonly busy = signal<CalculationView | null>(null);

  readonly notice = signal<Notice | null>(null);

  /** Raised when a calculation that this page didn't ask for is over. */
  readonly endedElsewhere = signal(0);

  /** Those asked for on this page: only they open their proposal or say how they ended. */
  private readonly askedHere = new Set<string>();

  /** The last one, for "Look longer". */
  private lastId: string | null = null;

  private timer: ReturnType<typeof setTimeout> | null = null;

  private request: Subscription | null = null;

  private isGone = false;

  constructor() {
    inject(DestroyRef).onDestroy(() => {
      // It goes on on the server: only the asking stops.
      this.isGone = true;
      this.stopAsking();
    });

    // One that a menu or dialog asked for is this page's own.
    effect(() => {
      if (this.asked.next() !== null) {
        untracked(() => {
          const calculationId = this.asked.take()!;

          this.notice.set(null);
          this.askedHere.add(calculationId);
          this.follow(calculationId);
        });
      }
    });
  }

  start(cause: CauseCode): void {
    this.send('starting the calculation', (idempotencyKey) =>
      this.api.post('/api/v1/planner/calculations', { body: { cause }, idempotencyKey }),
    );
  }

  lookLonger(): void {
    const calculationId = this.lastId;

    if (calculationId === null) {
      return;
    }

    this.send('looking longer', (idempotencyKey) =>
      this.api.post('/api/v1/planner/calculations/{calculation_id}/longer', {
        path: { calculation_id: calculationId },
        idempotencyKey,
      }),
    );
  }

  /** A calculation that was started elsewhere and is still busy. */
  follow(calculationId: string): void {
    if (this.lastId !== calculationId) {
      this.lastId = calculationId;
      this.ask(calculationId);
    }
  }

  cancel(): void {
    const calculationId = this.busy()?.calculation_id;

    if (!calculationId) {
      return;
    }

    void this.saves.run({
      doing: 'stopping the calculation',
      notDone: 'The calculation isn’t stopped.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/calculations/{calculation_id}/cancel', {
          path: { calculation_id: calculationId },
          idempotencyKey,
        }),
      done: () => {
        this.stopAsking();
        this.busy.set(null);

        return { text: 'Stopped. Your plan is unchanged' };
      },
    });
  }

  private send(
    doing: string,
    request: (idempotencyKey: string) => ReturnType<ApiClient['get']>,
  ): void {
    this.notice.set(null);

    void this.saves.run({
      doing,
      notDone: 'The plan isn’t being calculated.',
      send: request,
      done: (result) => {
        const view = result as CalculationView | null;

        if (view) {
          this.lastId = view.calculation_id;
          this.askedHere.add(view.calculation_id);
          this.take(view);
        }
      },
    });
  }

  private ask(calculationId: string): void {
    this.stopAsking();

    this.request = this.api
      .get('/api/v1/planner/calculations/{calculation_id}', {
        path: { calculation_id: calculationId },
      })
      .subscribe({
        next: (view) => this.take(view),
        // Offline or a server fault: ask again, the calculation goes on.
        error: () => this.askLater(calculationId),
      });
  }

  private askLater(calculationId: string): void {
    if (!this.isGone) {
      this.stopAsking();
      this.timer = setTimeout(() => this.ask(calculationId), CALCULATION_POLL_MS);
    }
  }

  private take(view: CalculationView): void {
    // A late answer about an older one must not stop following the newer one.
    if (this.isGone || view.calculation_id !== this.lastId) {
      return;
    }

    if (view.state === 'waiting' || view.state === 'running') {
      this.busy.set(view);
      this.askLater(view.calculation_id);
      return;
    }

    this.stopAsking();
    this.busy.set(null);

    const isAskedHere = this.askedHere.has(view.calculation_id);

    if (view.state === 'replaced' && view.replaced_by) {
      if (isAskedHere) {
        this.askedHere.add(view.replaced_by);
      }

      this.follow(view.replaced_by);
      return;
    }

    // Never move somebody who only has the page open: the page reads again and offers the plan.
    if (!isAskedHere) {
      this.endedElsewhere.update((count) => count + 1);
      return;
    }

    if (view.outcome === 'new_plan' && view.proposal_id) {
      void this.router.navigateByUrl(plannerLinks.proposal(view.proposal_id));
      return;
    }

    if (view.outcome === 'same_as_accepted') {
      const saved = view.draft_was_saved ? ' Your changes are saved.' : '';

      this.toasts.success(`Nothing changes.${saved}`);
      return;
    }

    this.notice.set(calculationNotice(view));
  }

  private stopAsking(): void {
    this.request?.unsubscribe();
    this.request = null;

    if (this.timer !== null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
  }
}
