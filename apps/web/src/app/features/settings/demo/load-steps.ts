import { Component, booleanAttribute, computed, input } from '@angular/core';

import { Icon } from '../../../shared/ui/icon/icon';
import type { Demo } from './demo-data';

/** What the server is doing while the demo data loads (F6.4 and F23.20). */
@Component({
  selector: 'app-load-steps',
  imports: [Icon],
  host: { class: 'block' },
  template: `
    <ul class="col g12">
      @if (afterSetup()) {
        <li>
          <span class="st ok">
            <app-icon name="check" />

            Password saved
          </span>
        </li>
      }

      <li class="row g8 b" role="status">
        <span class="spin" aria-hidden="true"></span>

        <span>{{ models() }}</span>
      </li>

      @if (demo()?.printer === 'recording') {
        <li class="m">Starting the simulated printer</li>
      }
    </ul>
  `,
})
export class LoadSteps {
  readonly demo = input.required<Demo | null>();

  readonly afterSetup = input(false, { transform: booleanAttribute });

  protected readonly models = computed(() => {
    const demo = this.demo();

    return demo?.state === 'loading'
      ? `Adding demo models, ${demo.models_done} of ${demo.models_total}`
      : 'Adding demo models';
  });
}
