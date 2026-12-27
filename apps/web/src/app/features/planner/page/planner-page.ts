/** `/planner`: the accepted plan, or what stands there while there is none. */
import { Component, computed, effect, inject, untracked } from '@angular/core';

import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { openWeighDrawer } from '../../filament/weigh/weigh-drawer';
import {
  LoadContent,
  LoadSkeleton,
  LoadState,
  SkeletonRows,
  SkeletonText,
} from '../../../shared/ui/feedback';
import { Surfaces, openMenu } from '../../../shared/ui/surface';
import { CalculationPanel } from '../calculating/calculation-panel';
import { plannerLinks } from '../data/planner-links';
import { PlanCalculation } from '../data/plan-calculation';
import { PlanPageStore } from '../data/plan-page-store';
import { PlannerStore } from '../data/planner-store';
import type { PanelCommand } from '../panels/panel-buttons';
import { PlanActions } from '../panels/plan-actions';
import { FinishedPlan } from '../states/finished-plan';
import { FirstUse } from '../states/first-use';
import { WaitingProjects } from '../states/waiting-projects';
import type { NoticeAction } from '../text/calculation-text';
import { AcceptedPlan } from './accepted-plan';
import { changePlanEntries } from './change-plan-menu';
import { RouterLink } from '@angular/router';

@Component({
  selector: 'app-planner-page',
  imports: [
    AcceptedPlan,
    CalculationPanel,
    FinishedPlan,
    FirstUse,
    LoadContent,
    LoadSkeleton,
    LoadState,
    RouterLink,
    SkeletonRows,
    SkeletonText,
    WaitingProjects,
  ],
  providers: [PlannerStore, PlanPageStore, PlanCalculation],
  templateUrl: './planner-page.html',
  host: { class: 'block' },
})
export class PlannerPage {
  protected readonly store = inject(PlannerStore);

  protected readonly planStore = inject(PlanPageStore);

  protected readonly calculation = inject(PlanCalculation);

  protected readonly connection = inject(Connection);

  protected readonly viewport = inject(Viewport);

  private readonly actions = inject(PlanActions);

  private readonly surfaces = inject(Surfaces);

  protected readonly projectsLink = plannerLinks.projects;

  protected readonly rulesLink = plannerLinks.rules;

  /** A "Show 24 more" that didn't arrive; the earlier rows stay. */
  protected readonly moreFailed = computed(
    () => this.store.list.outdated() && this.store.list.refreshFailed(),
  );

  constructor() {
    effect(() => {
      const calculationId = this.planStore.plan.data()?.page.calculation_id;

      if (calculationId) {
        untracked(() => this.calculation.follow(calculationId));
      }
    });

    effect(() => {
      if (this.calculation.endedElsewhere() > 0) {
        untracked(() => this.planStore.plan.reload());
      }
    });
  }

  protected run(command: PanelCommand): void {
    switch (command.kind) {
      case 'calculate':
        return this.calculation.start(command.cause);
      case 'accept_change':
        return this.actions.acceptChange(command.offer);
      case 'keep_plan':
        return this.actions.keepPlan(command.spoolId, command.weighedAt);
      case 'leave_outside':
        return this.actions.leaveOutside(command.attemptId);
      case 'link_print':
        return this.actions.linkPrint(command.attemptId);
      case 'enter_end':
        return this.actions.enterEnd(command.attemptId);
      case 'weigh':
        openWeighDrawer(this.surfaces, { spoolId: command.spoolId });
        return;
      case 'discard_draft':
        return this.actions.discardDraft();
      case 'keep_out':
        return this.actions.keepOut(command.runId);
      case 'add_to_plan':
        return this.actions.addToPlan(command.runId, () =>
          this.calculation.start('plates_changed'),
        );
      case 'missed':
        return this.actions.answerMissed(command.runId, command.plannedAt, command.answer);
    }
  }

  protected openChangePlan(origin: HTMLElement): void {
    const entries = changePlanEntries({
      offline: this.connection.isOffline(),
      calculate: () => this.calculation.start('calculated_again'),
      remove: () => this.actions.removePlan(origin),
    });

    openMenu(this.surfaces, { title: 'Change plan', origin, entries });
  }

  protected answerNotice(action: NoticeAction): void {
    if (action === 'longer') {
      this.calculation.lookLonger();
    } else {
      this.calculation.start('calculated_again');
    }
  }
}
