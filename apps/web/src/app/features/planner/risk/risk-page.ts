/** Before a plate that has no spool for a second try (boards K14 and K15). */
import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import {
  LoadContent,
  LoadSkeleton,
  LoadState,
  Note,
  SkeletonRows,
  SkeletonText,
} from '../../../shared/ui/feedback';
import { PlanCalculation } from '../calculating/calculation';
import { CalculationStatus } from '../calculating/calculation-status';
import { plannerLinks } from '../data/planner-links';
import { ShortageList } from '../proposal/shortage-list';
import { SmallestChanges } from '../proposal/smallest-changes';
import { plateName, whenText } from '../proposal/words';

type RiskView = components['schemas']['RiskView'];

const ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

@Component({
  selector: 'app-planner-risk-page',
  imports: [
    CalculationStatus,
    LoadContent,
    LoadSkeleton,
    LoadState,
    Note,
    RouterLink,
    ShortageList,
    SkeletonRows,
    SkeletonText,
    SmallestChanges,
  ],
  providers: [PlanCalculation],
  host: { class: 'block' },
  template: `
    <app-load-state
      [resource]="risk"
      failedTitle="The risk warning didn’t load"
      safeText="Your plan and reserved filament are safe."
      what="Loading the risk warning"
    >
      <ng-template appLoadSkeleton>
        <div class="col g24">
          <app-skeleton-text />

          <app-skeleton-rows />
        </div>
      </ng-template>

      <ng-template appLoadContent let-view>
        @if (view.plate) {
          <div class="col g24">
            <header class="col g4">
              <h1 class="t1" data-page-title>
                If {{ name(view) }} fails, no spool can hold a second try
              </h1>

              <p class="m">It starts {{ whenText(view.starts_at) }}.</p>
            </header>

            <app-shortage-list [shortages]="view.shortages" />

            <app-calculation-status />

            <app-smallest-changes
              [changes]="view.choices"
              [busy]="calculation.busy()"
              (taken)="calculate()"
            />

            @if (view.is_kept) {
              <app-note kind="ok" heading="You chose to keep the plan" />
            }

            <div class="row g12 wrap">
              @if (!view.is_kept) {
                <button
                  type="button"
                  class="btn pri"
                  [disabled]="keeping() || connection.isOffline()"
                  [attr.aria-busy]="keeping()"
                  (click)="keep(view)"
                >
                  Keep the plan
                </button>
              }

              <a class="btn" routerLink="/filament/add">Add spool</a>

              <a class="btn" [routerLink]="links.plan">Back to the plan</a>
            </div>
          </div>
        }
      </ng-template>
    </app-load-state>
  `,
})
export class RiskPage {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly saves = inject(SaveActions);

  protected readonly connection = inject(Connection);

  protected readonly calculation = inject(PlanCalculation);

  /** `?plate=` from the address. */
  readonly plate = input<string>();

  private readonly plateId = computed(() => {
    const plate = this.plate();

    return plate && ID.test(plate) ? plate : null;
  });

  protected readonly risk = createResource<{ plate: string | null }, RiskView>({
    params: () => ({ plate: this.plateId() }),
    load: ({ plate }) => this.api.get('/api/v1/planner/risk', { query: plate ? { plate } : {} }),
  });

  protected readonly keeping = signal(false);

  protected readonly links = plannerLinks;

  protected readonly whenText = whenText;

  constructor() {
    // A plate that isn't next any more has no page: the planner shows what is.
    effect(() => {
      const view = this.risk.data();

      if (view && view.plate === null && !this.risk.busy()) {
        untracked(() => void this.router.navigateByUrl(plannerLinks.plan, { replaceUrl: true }));
      }
    });
  }

  protected name(view: RiskView): string {
    return view.plate ? plateName(view.plate) : '';
  }

  protected calculate(): void {
    this.calculation.start({ cause: 'calculated_again' });
  }

  protected keep(view: RiskView): void {
    const runId = view.plate?.run_id;

    if (!runId) {
      return;
    }

    this.keeping.set(true);

    void this.saves.run({
      doing: 'keeping the plan',
      notDone: 'That isn’t saved.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/runs/{run_id}/keep-risk', {
          path: { run_id: runId },
          idempotencyKey,
        }),
      readStored: () => of(null),
      refused: () => this.keeping.set(false),
      done: () => {
        this.keeping.set(false);
        void this.router.navigateByUrl(plannerLinks.plan);

        return { text: 'The plan stays as it is' };
      },
    });
  }
}
