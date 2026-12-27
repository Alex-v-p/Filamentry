import { Component, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ProblemBlock } from '../../../shared/ui/feedback';
import { plannerLinks } from '../data/planner-links';

/** Stands in for a page of the planner that a later slice builds. Nothing links to it until then. */
@Component({
  selector: 'app-planner-not-here-yet',
  imports: [ProblemBlock, RouterLink],
  host: { class: 'block' },
  template: `
    <app-problem-block class="panel p-6" icon="q" [level]="1" [heading]="heading()">
      <a class="btn pri" [routerLink]="planner">Back to the plan</a>
    </app-problem-block>
  `,
})
export class NotHereYet {
  readonly heading = input.required<string>();

  protected readonly planner = plannerLinks.plan;
}
