import { Component, computed, input, output } from '@angular/core';

import { formatDuration } from '../../../core/format/duration';

/** "Looking for the best plan" (boards K36 and K37). */
@Component({
  selector: 'app-calculation-panel',
  host: { class: 'block' },
  template: `
    <section class="panel col g12 p-6">
      <h2 class="t2" role="status">Looking for the best plan</h2>

      <div
        class="meter"
        role="progressbar"
        aria-label="Time used"
        aria-valuemin="0"
        [attr.aria-valuemax]="secondsLimit()"
        [attr.aria-valuenow]="secondsUsed()"
        [attr.aria-valuetext]="timeText()"
      >
        <span class="bg-ink" [style.width.%]="percent()"></span>
      </div>

      <p class="m s">{{ timeText() }}. You can leave this page; the calculation goes on.</p>

      <button type="button" class="btn self-start" (click)="cancelAsked.emit()">Cancel</button>
    </section>
  `,
})
export class CalculationPanel {
  /** The bar shows time used, not how far the calculation is. */
  readonly secondsUsed = input.required<number>();

  readonly secondsLimit = input.required<number>();

  readonly cancelAsked = output<void>();

  protected readonly percent = computed(() =>
    this.secondsLimit() > 0 ? Math.min(100, (this.secondsUsed() / this.secondsLimit()) * 100) : 0,
  );

  protected readonly timeText = computed(
    () =>
      `${formatDuration(this.secondsUsed())} used of at most ${formatDuration(this.secondsLimit())}`,
  );
}
