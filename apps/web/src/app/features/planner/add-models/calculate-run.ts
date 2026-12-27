/**
 * Calculates a proposal and follows it (docs/design/D5.md, "Calculating"), for "See the new plan"
 * and for adding models without an accepted plan. Calculating reserves nothing.
 */
import { Component, DestroyRef, inject, input, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { Subscription } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { randomId } from '../../../core/api/random-id';
import { Note } from '../../../shared/ui/feedback';
import { CalculationPanel } from '../calculating/calculation-panel';
import { plannerLinks } from '../data/planner-links';
import { CALCULATION_POLL_MS } from '../data/planner-store';

type Calculation = components['schemas']['CalculationView'];

export type CalculationCause = components['schemas']['CauseCode'];

interface Outcome {
  heading: string;
  body?: string;
}

/** What is said when there is no proposal to open. */
export function outcomeWords(calculation: Calculation): Outcome {
  switch (calculation.outcome) {
    case 'same_as_accepted':
      return {
        heading: 'Your plan stays the same',
        body: calculation.draft_was_saved ? 'Your changes are saved.' : undefined,
      };
    case 'nothing_to_plan':
      return { heading: 'There is nothing to plan' };
    case 'no_hours':
      return {
        heading: 'No plan without your hours',
        body: 'Say when you can swap plates first, under Hours and rules.',
      };
    case 'end_unknown':
      return {
        heading: 'Nobody knows when the print on the printer ends',
        body: 'Say when it ends on the planner, then calculate again.',
      };
    case 'input_changed':
      return { heading: 'Something changed meanwhile', body: 'Calculate again.' };
    case 'time_was_up':
      return { heading: 'No plan found in time', body: 'Your plan stays as it is.' };
    default:
      return { heading: 'No plan could be worked out', body: 'Your plan stays as it is.' };
  }
}

@Component({
  selector: 'app-calculate-run',
  imports: [CalculationPanel, Note, RouterLink],
  host: { class: 'col g12' },
  template: `
    @if (running(); as calculation) {
      <p class="sr-only" role="status">Looking for the best plan</p>

      <app-calculation-panel
        [secondsUsed]="calculation.used_s"
        [secondsLimit]="calculation.limit_s"
        (cancelAsked)="cancel()"
      />
    }

    @if (starting()) {
      <p class="s m" role="status">Calculating</p>
    }

    @if (message(); as said) {
      <app-note [heading]="said.heading" [body]="said.body" role="status" />

      <p class="row g8 wrap">
        <button type="button" class="btn" (click)="start(lastCause)">Calculate again</button>

        <a class="btn" [routerLink]="plan">Back to the plan</a>
      </p>
    }
  `,
})
export class CalculateRun {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  /** The cause to calculate with as soon as this appears; null: wait for `start`. */
  readonly autoStart = input<CalculationCause | null>(null);

  protected readonly plan = plannerLinks.plan;

  protected readonly starting = signal(false);

  protected readonly running = signal<Calculation | null>(null);

  protected readonly message = signal<Outcome | null>(null);

  protected lastCause: CalculationCause = 'calculated_again';

  private timer: ReturnType<typeof setTimeout> | undefined;

  private request: Subscription | null = null;

  constructor() {
    inject(DestroyRef).onDestroy(() => {
      // The calculation itself goes on: only Cancel stops it.
      clearTimeout(this.timer);
      this.request?.unsubscribe();
    });

    queueMicrotask(() => {
      const cause = this.autoStart();

      if (cause) {
        this.start(cause);
      }
    });
  }

  start(cause: CalculationCause): void {
    if (this.starting() || this.running()) {
      return;
    }

    this.lastCause = cause;
    this.message.set(null);
    this.starting.set(true);

    this.request = this.api
      .post('/api/v1/planner/calculations', { body: { cause }, idempotencyKey: randomId() })
      .subscribe({
        next: (calculation) => this.follow(calculation),
        error: (error: unknown) => this.fail(error),
      });
  }

  protected cancel(): void {
    const calculation = this.running();

    if (!calculation) {
      return;
    }

    clearTimeout(this.timer);
    this.request?.unsubscribe();

    this.request = this.api
      .post('/api/v1/planner/calculations/{calculation_id}/cancel', {
        path: { calculation_id: calculation.calculation_id },
        idempotencyKey: randomId(),
      })
      .subscribe({
        next: () => this.stop(null),
        error: (error: unknown) => this.fail(error),
      });
  }

  private follow(calculation: Calculation): void {
    this.starting.set(false);

    if (calculation.state === 'waiting' || calculation.state === 'running') {
      this.running.set(calculation);
      this.poll(calculation.calculation_id);
      return;
    }

    if (calculation.state === 'replaced' && calculation.replaced_by) {
      this.poll(calculation.replaced_by);
      return;
    }

    if (calculation.proposal_id && calculation.state === 'done') {
      this.stop(null);
      void this.router.navigateByUrl(plannerLinks.proposal(calculation.proposal_id));
      return;
    }

    this.stop(calculation.state === 'cancelled' ? null : outcomeWords(calculation));
  }

  private poll(calculationId: string): void {
    this.timer = setTimeout(() => {
      this.request = this.api
        .get('/api/v1/planner/calculations/{calculation_id}', {
          path: { calculation_id: calculationId },
        })
        .subscribe({
          next: (calculation) => this.follow(calculation),
          // A lost answer says nothing about the calculation: ask again.
          error: () => this.poll(calculationId),
        });
    }, CALCULATION_POLL_MS);
  }

  private fail(error: unknown): void {
    const problem = ApiProblem.from(error);

    this.stop({ heading: 'The calculation didn’t start', body: problem.detail });
  }

  private stop(message: Outcome | null): void {
    this.starting.set(false);
    this.running.set(null);
    this.message.set(message);
  }
}
