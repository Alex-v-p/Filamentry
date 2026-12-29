import { Component, booleanAttribute, computed, inject, input } from '@angular/core';

import { Clock } from '../../../core/format/clock';
import { ServerClock } from '../../../core/format/server-clock';
import { DemoState } from '../../../core/demo/demo-state';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { Tooltip } from '../surface';
import { TimeStyle, formatWhen } from './times';

let nextTipId = 0;

/**
 * A moment that keeps ticking. A relative one can get focus and then, like on hover, shows the
 * full date and time; not on touch.
 */
@Component({
  selector: 'app-time',
  imports: [Tooltip],
  template: `
    @if (when(); as when) {
      @if (when.isRelative) {
        <span
          class="inline-block"
          tabindex="0"
          [appTooltip]="when.full"
          [attr.aria-describedby]="tipId"
        >
          <time [attr.datetime]="value()">{{ when.text }}</time>

          <!-- For a screen reader, also while the tooltip is not shown. -->
          <span hidden [id]="tipId">{{ when.full }}</span>
        </span>
      } @else {
        <time [attr.datetime]="value()">{{ when.text }}</time>
      }
    } @else {
      <span class="m">Unknown</span>
    }
  `,
})
export class TimeText {
  readonly value = input.required<string | null | undefined>();

  readonly timeStyle = input<TimeStyle>('recent');

  readonly expected = input(false, { transform: booleanAttribute });

  readonly withTime = input(false, { transform: booleanAttribute });

  /** The time belongs to a demo item. */
  readonly demo = input(false, { transform: booleanAttribute });

  /** The time starts a line, so its first word gets a capital. */
  readonly capital = input(false, { transform: booleanAttribute });

  protected readonly tipId = `time-tip-${nextTipId++}`;

  private readonly clock = inject(Clock);

  private readonly serverClock = inject(ServerClock);

  private readonly demoState = inject(DemoState);

  private readonly printer = inject(PRINTER_STATUS_SOURCE);

  protected readonly when = computed(() => {
    const demo = this.demo();
    const recorded = demo && !this.demoState.usesFullDates();
    const recordingOffset = recorded ? this.printer.snapshot()?.clockOffsetMs : undefined;
    const nowMs = this.clock.now() + (recordingOffset ?? this.serverClock.offsetMs());

    return formatWhen(this.value(), nowMs, {
      style: this.timeStyle(),
      expected: this.expected(),
      withTime: this.withTime(),
      capital: this.capital(),
      fullDate: demo && recordingOffset === undefined,
    });
  });
}
