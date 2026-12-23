import { Component, input, output } from '@angular/core';

import { Icon } from '../../shared/ui/icon/icon';
import { OFFLINE_REASON_ID } from './connection';

/** Board P10.15: a plan made with older numbers can't be accepted. */
@Component({
  selector: 'app-plan-outdated',
  imports: [Icon],
  template: `
    <div class="note warn" role="status">
      <app-icon name="clock" />

      <div class="grow">
        <p class="b">Your spools changed since this plan was made</p>

        <p class="s">{{ change() }} Work out the plan again to be sure it fits.</p>
      </div>
    </div>

    <div>
      <button
        type="button"
        class="btn pri"
        [attr.aria-disabled]="offline() || null"
        [attr.aria-describedby]="offline() ? reasonId : null"
        (click)="offline() || workOutAgain.emit()"
      >
        <app-icon name="reset" />

        Work out again
      </button>
    </div>
  `,
  host: { class: 'col g12' },
})
export class PlanOutdated {
  /** What changed, as a sentence: "Black B has 155 g now." */
  readonly change = input.required<string>();

  readonly offline = input(false);

  readonly workOutAgain = output<void>();

  protected readonly reasonId = OFFLINE_REASON_ID;
}
