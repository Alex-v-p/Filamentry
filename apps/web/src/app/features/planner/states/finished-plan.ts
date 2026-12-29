import { Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import type { PageView } from '../data/page-types';
import { plannerLinks } from '../data/planner-links';
import { finishedText } from '../text/page-text';

/** The last plan, until a new one is accepted (board K24.22). */
@Component({
  selector: 'app-planner-finished-plan',
  imports: [RouterLink],
  host: { class: 'panel col g8 items-start p-5' },
  template: `
    <h2 class="t2">{{ heading() }}</h2>

    @if (text()) {
      <p>{{ text() }}</p>
    }

    <div class="row wrap g8">
      <a class="btn" [routerLink]="versions">Earlier versions</a>

      <a class="btn pri" [routerLink]="addModels">Add models</a>
    </div>
  `,
})
export class FinishedPlan {
  readonly page = input.required<PageView>();

  protected readonly versions = plannerLinks.versions;

  protected readonly addModels = plannerLinks.addModels;

  protected readonly heading = computed(() => {
    const waiting = this.page().left_out;

    return waiting
      ? `Scheduled plates finished · ${waiting} still waiting`
      : 'Scheduled plates finished';
  });

  protected readonly text = computed(() => {
    const { plan, now, left_out: leftOut } = this.page();

    return finishedText(plan?.closed_at ?? null, now, leftOut);
  });
}
