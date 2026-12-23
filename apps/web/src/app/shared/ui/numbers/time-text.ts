import { Component, booleanAttribute, computed, inject, input, signal } from '@angular/core';

import { Clock } from '../../../core/format/clock';
import { ServerClock } from '../../../core/format/server-clock';
import { TimeStyle, formatWhen } from './times';

let nextTipId = 0;

/**
 * A moment that keeps ticking. A relative one can get focus and then, like on hover, shows the
 * full date and time. Escape hides that again.
 */
@Component({
  selector: 'app-time',
  template: `
    @if (when(); as when) {
      @if (when.isRelative) {
        <span
          class="relative inline-block"
          tabindex="0"
          (mouseenter)="show()"
          (mouseleave)="hide()"
          (focus)="show()"
          (blur)="hide()"
          (keydown.escape)="hideOnEscape($event)"
          [attr.aria-describedby]="tipId"
        >
          <time [attr.datetime]="value()">{{ when.text }}</time>

          <span
            role="tooltip"
            class="tip absolute bottom-full left-0 z-20 mb-1.5 w-max"
            [id]="tipId"
            [class.hidden]="!isShown()"
            >{{ when.full }}</span
          >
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

  protected readonly tipId = `time-tip-${nextTipId++}`;

  private readonly clock = inject(Clock);

  private readonly serverClock = inject(ServerClock);

  protected readonly isShown = signal(false);

  protected readonly when = computed(() =>
    formatWhen(this.value(), this.clock.now() + this.serverClock.offsetMs(), {
      style: this.timeStyle(),
      expected: this.expected(),
      withTime: this.withTime(),
    }),
  );

  protected show(): void {
    this.isShown.set(true);
  }

  protected hide(): void {
    this.isShown.set(false);
  }

  protected hideOnEscape(event: Event): void {
    // Only the tooltip closes; a drawer around it stays.
    if (this.isShown()) {
      event.preventDefault();
      event.stopPropagation();
      this.hide();
    }
  }
}
