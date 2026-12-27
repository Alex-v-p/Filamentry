import { Component, computed, effect, inject, input, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { PlanCalculation } from '../calculating/calculation';
import { CalculationStatus } from '../calculating/calculation-status';
import { plannerLinks } from '../data/planner-links';
import { ShortageList } from '../proposal/shortage-list';
import { SmallestChanges } from '../proposal/smallest-changes';
import { ProposalView, plateName } from '../proposal/words';

/**
 * "A plate failed" and no spool can hold the second try (boards K16 and K17). The planner page
 * puts it above "Plates in order", with its open proposal. It draws nothing for any other one.
 */
@Component({
  selector: 'app-planner-failed-plate',
  imports: [CalculationStatus, RouterLink, ShortageList, SmallestChanges],
  providers: [PlanCalculation],
  host: { class: 'block empty:hidden' },
  template: `
    @if (failed(); as view) {
      <section class="col g12" aria-labelledby="failed-heading">
        <h2 class="t2" id="failed-heading">{{ heading(view) }}</h2>

        <p>{{ view.headline }}</p>

        <app-shortage-list [shortages]="view.shortages" />

        <app-calculation-status [proposalId]="view.plan_id" />

        <app-smallest-changes
          [changes]="view.smallest_changes"
          [busy]="calculation.busy()"
          restLabel="Leave it for later"
          (taken)="calculateAgain(view)"
        />

        <a class="btn self-start" [routerLink]="link(view)">See the whole proposal</a>
      </section>
    }
  `,
})
export class FailedPlate {
  private readonly api = inject(ApiClient);

  protected readonly calculation = inject(PlanCalculation);

  readonly proposalId = input.required<string | null>();

  private readonly proposal = createResource<string, ProposalView>({
    params: () => this.proposalId() ?? undefined,
    load: (plan_id) => this.api.get('/api/v1/planner/proposals/{plan_id}', { path: { plan_id } }),
  });

  protected readonly failed = computed(() => {
    const view = this.proposal.data();

    if (!view || view.state !== 'proposal' || view.can_accept || !view.shortages.length) {
      return null;
    }

    return view.causes.some((cause) => cause.code === 'print_failed') ? view : null;
  });

  constructor() {
    effect(() => {
      this.proposalId();

      untracked(() => this.calculation.dismiss());
    });
  }

  protected heading(view: ProposalView): string {
    return view.about ? `${plateName(view.about)} failed` : 'A plate failed';
  }

  protected link(view: ProposalView): string {
    return plannerLinks.proposal(view.plan_id);
  }

  protected calculateAgain(view: ProposalView): void {
    this.calculation.dismiss();
    this.calculation.start({ cause: 'calculated_again', proposal_id: view.plan_id });
  }
}
