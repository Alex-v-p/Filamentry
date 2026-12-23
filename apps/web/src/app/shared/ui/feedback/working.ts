import { Component, computed, inject, input } from '@angular/core';

import { Clock } from '../../../core/format/clock';
import { formatPrintTime } from '../numbers/units';

/** Work that can't be measured: no made-up percentage, only the step and how long it has gone. */
@Component({
  selector: 'app-working',
  host: { class: 'row g12', role: 'status' },
  template: `
    <span class="spin" aria-hidden="true"></span>

    <div>
      <p class="b">{{ step() }}</p>

      <p class="s m">
        {{ detail() }}
        <span aria-hidden="true">Going for {{ elapsed() }}.</span>
      </p>
    </div>
  `,
})
export class Working {
  readonly step = input.required<string>();

  /** `"11 plates, 5 spools."` */
  readonly detail = input('');

  /** When the work started, in milliseconds since 1970. */
  readonly startedAtMs = input.required<number>();

  private readonly clock = inject(Clock);

  // Hidden from screen readers above: a live region would read it out every second.
  protected readonly elapsed = computed(() => {
    const seconds = Math.max(0, Math.floor((this.clock.now() - this.startedAtMs()) / 1000));

    // Print times round up, but time that has passed must not be overstated.
    const wholeMinutes = seconds - (seconds % 60);

    return formatPrintTime(seconds < 60 ? seconds : wholeMinutes);
  });
}
