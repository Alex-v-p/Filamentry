import { Component, booleanAttribute, computed, inject, input } from '@angular/core';

import { DemoState } from '../../../core/demo/demo-state';
import { Clock } from '../../../core/format/clock';
import { ServerClock } from '../../../core/format/server-clock';
import { Status } from '../feedback/status';
import { DEFAULT_OLD_AFTER_DAYS, formatWhen, weightAge } from './times';

/**
 * When a weight was measured. An old reading is marked. A demo item whose dates are written in full
 * shows that date in place of its age.
 */
@Component({
  selector: 'app-weight-age',
  imports: [Status],
  template: `
    @if (age(); as age) {
      @if (age.isOld) {
        <app-status kind="warn" icon="clock" [words]="'Measured ' + when()" />
      } @else {
        Measured {{ when() }}
      }
    } @else {
      Measured at an unknown time
    }
  `,
})
export class WeightAgeText {
  readonly measuredAt = input.required<string | null | undefined>();

  /** After this many days a reading is old; the owner can change it in Settings. */
  readonly oldAfterDays = input(DEFAULT_OLD_AFTER_DAYS);

  /** The weight belongs to a demo item. */
  readonly demo = input(false, { transform: booleanAttribute });

  private readonly clock = inject(Clock);

  private readonly serverClock = inject(ServerClock);

  private readonly demoState = inject(DemoState);

  private readonly now = computed(() => this.clock.now() + this.serverClock.offsetMs());

  protected readonly age = computed(() =>
    weightAge(this.measuredAt(), this.now(), this.oldAfterDays()),
  );

  protected readonly when = computed(() => {
    if (this.demo() && this.demoState.usesFullDates()) {
      return formatWhen(this.measuredAt(), this.now(), { fullDate: true })?.text;
    }

    return this.age()?.text;
  });
}
