import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import { Status } from '../../../shared/ui/feedback';
import { plannerLinks } from '../data/planner-links';
import { CalculationOutcome, noPlanWords } from '../rules/calculation-outcome';
import { CalculationRun } from '../rules/calculation-run';
import { createWhen, plateName, swapHours, timelineBars, timelineWords } from '../rules/plan-words';
import { DayTimeline } from '../timeline/day-timeline';

type NightPlan = components['schemas']['NightPlanView'];

type Nights = components['schemas']['NightsView'];

const COLUMNS: Record<NightPlan['choice'], { title: string; text: string }> = {
  fastest: { title: 'Fastest', text: 'Prints may end at night and wait on the bed.' },
  no_ends_at_night: {
    title: 'No finishes at night',
    text: 'Prints still run at night, but every one ends outside your sleep hours.',
  },
  no_printing_at_night: {
    title: 'No printing at night',
    text: 'The printer is quiet while you sleep.',
  },
};

/** Three plans for the nights, side by side (boards K12 and K13). Choosing one shows it first. */
@Component({
  selector: 'app-planner-nights-page',
  imports: [Button, CalculationOutcome, DayTimeline, RouterLink, Status],
  providers: [CalculationRun],
  templateUrl: './nights-page.html',
  host: { class: 'block' },
})
export class NightsPage {
  private readonly api = inject(ApiClient);

  private readonly run = inject(CalculationRun);

  protected readonly viewport = inject(Viewport);

  protected readonly planner = plannerLinks.plan;

  protected readonly columns = COLUMNS;

  protected readonly when = createWhen();

  protected readonly plateName = plateName;

  protected readonly noPlanWords = noPlanWords;

  protected readonly bars = timelineBars;

  protected readonly hours = swapHours;

  private readonly fromRules =
    inject(Router).currentNavigation()?.extras.state ?? history.state ?? {};

  /** The rules as they stood on the rules page, saved or not. */
  private readonly settings: components['schemas']['SettingsRequest'] | null =
    this.fromRules['settings'] ?? null;

  /** A plan is calculated with the saved rules, so these columns can't be chosen yet. */
  protected readonly isUnsaved: boolean = this.fromRules['isUnsaved'] === true;

  protected readonly rules = plannerLinks.rules;

  protected readonly nights = signal<Nights | null>(null);

  protected readonly busy = this.run.busy;

  protected readonly hasAccepted = computed(
    () => this.nights()?.plans.some((plan) => plan.is_accepted_plan) ?? false,
  );

  constructor() {
    effect(() => {
      const found = this.run.view()?.nights;

      if (found) {
        untracked(() => this.nights.set(found));
      }
    });

    this.calculate();
  }

  protected words(plan: NightPlan): string {
    return timelineWords(plan.rows, this.when);
  }

  protected exceptions(plan: NightPlan): string {
    return plan.exceptions.map(plateName).join(', ');
  }

  protected choose(plan: NightPlan): void {
    this.run.start((idempotencyKey) =>
      this.api.post('/api/v1/planner/calculations', {
        body: { cause: 'nights', night_switches: plan.switches },
        idempotencyKey,
      }),
    );
  }

  private calculate(): void {
    this.run.start((idempotencyKey) =>
      this.api.post('/api/v1/planner/nights', {
        body: { settings: this.settings },
        idempotencyKey,
      }),
    );
  }
}
