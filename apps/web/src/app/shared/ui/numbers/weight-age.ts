import { Component, computed, inject, input } from '@angular/core';

import { Clock } from '../../../core/format/clock';
import { ServerClock } from '../../../core/format/server-clock';
import { Status } from '../feedback/status';
import { weightAge } from './times';

/** When a weight was measured. After 30 days it is marked as an old reading. */
@Component({
  selector: 'app-weight-age',
  imports: [Status],
  template: `
    @if (age(); as age) {
      @if (age.isOld) {
        <app-status kind="warn" icon="clock" [words]="'Measured ' + age.text" />
      } @else {
        Measured {{ age.text }}
      }
    } @else {
      Measured at an unknown time
    }
  `,
})
export class WeightAgeText {
  readonly measuredAt = input.required<string | null | undefined>();

  private readonly clock = inject(Clock);

  private readonly serverClock = inject(ServerClock);

  protected readonly age = computed(() =>
    weightAge(this.measuredAt(), this.clock.now() + this.serverClock.offsetMs()),
  );
}
