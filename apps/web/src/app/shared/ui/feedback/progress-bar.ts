import { Component, computed, input } from '@angular/core';

import { formatPercent } from '../numbers/units';

/**
 * Progress that can be measured: uploads, imports and background jobs. What is done is also said
 * in words. A line below and a button to stop are projected.
 */
@Component({
  selector: 'app-progress-bar',
  host: { class: 'col g8' },
  template: `
    <div class="row sp">
      <span class="b min-w-0 break-all">{{ label() }}</span>

      <span class="b nw">{{ percentText() ?? 'Unknown' }}</span>
    </div>

    <div
      class="meter"
      role="progressbar"
      aria-valuemin="0"
      aria-valuemax="100"
      [class.hatch]="percentText() === null"
      [attr.aria-label]="label()"
      [attr.aria-valuenow]="percent() === null ? null : floored()"
      [attr.aria-valuetext]="percentText() ?? 'Unknown'"
    >
      @if (percent() !== null) {
        <span class="bg-ink" [style.width.%]="floored()"></span>
      }
    </div>

    <ng-content />
  `,
})
export class ProgressBar {
  readonly label = input.required<string>();

  /** 0 to 100; null when it isn't known, and then the bar is hatched. */
  readonly percent = input.required<number | null>();

  protected readonly floored = computed(() =>
    Math.min(100, Math.max(0, Math.floor(this.percent() ?? 0))),
  );

  protected readonly percentText = computed(() =>
    formatPercent(this.percent() === null ? null : this.floored()),
  );
}
