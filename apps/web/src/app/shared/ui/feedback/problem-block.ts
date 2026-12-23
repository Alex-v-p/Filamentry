import { Component, input } from '@angular/core';

import { Icon } from '../icon/icon';
import { IconName } from '../icon/icons';

/** A message in place of the page's content (boards P10.2 and P10.5). Buttons are projected. */
@Component({
  selector: 'app-problem-block',
  imports: [Icon],
  host: { class: 'block' },
  template: `
    <div class="col g12 max-w-[440px] items-start">
      <app-icon [name]="icon()" [size]="28" />

      <h2 class="t2">{{ heading() }}</h2>

      <p class="m">{{ text() }}</p>

      <div class="row g8 wrap empty:hidden">
        <ng-content />
      </div>
    </div>
  `,
})
export class ProblemBlock {
  readonly icon = input.required<IconName>();

  readonly heading = input.required<string>();

  readonly text = input.required<string>();
}
