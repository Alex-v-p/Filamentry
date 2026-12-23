import { Component, input } from '@angular/core';

import { Icon } from '../../shared/ui/icon/icon';
import type { IconName } from '../../shared/ui/icon/icons';

/**
 * A block in place of a page (boards P10.2, P10.5, P10.8, P10.9): icon, title, explanation and
 * the buttons given as content.
 */
@Component({
  selector: 'app-page-problem',
  imports: [Icon],
  template: `
    <div class="panel p-6">
      <div class="col g12 max-w-[440px] items-start">
        <app-icon [name]="icon()" [size]="28" />

        @if (level() === 1) {
          <h1 class="t2">{{ heading() }}</h1>
        } @else {
          <h2 class="t2">{{ heading() }}</h2>
        }

        @if (text(); as explanation) {
          <p class="m">{{ explanation }}</p>
        }

        <div class="row g8 wrap">
          <ng-content />
        </div>
      </div>
    </div>
  `,
  host: { class: 'block' },
})
export class PageProblem {
  readonly icon = input.required<IconName>();

  readonly heading = input.required<string>();

  readonly text = input<string>();

  /** 2 where the page already has its title, as under the phone's top bar. */
  readonly level = input<1 | 2>(1);
}
