import { Component, computed, input, output } from '@angular/core';

import { Button } from '../button/button';
import { Icon } from '../icon/icon';
import { groupThousands } from '../numbers/amounts';

/**
 * The library's way to more: "Show 24 more" and how many are shown. The caller puts the focus on
 * the first new item.
 */
@Component({
  selector: 'app-show-more',
  imports: [Button, Icon],
  host: { class: 'row g16 wrap justify-center' },
  template: `
    @if (shown() < total()) {
      @if (failed()) {
        <p class="s m" role="alert">More {{ noun() }} didn’t load.</p>
      }

      <!-- One button for both states, so that the focus stays on it. -->
      <button appButton [busy]="busy()" busyText="Loading" (click)="more.emit()">
        @if (failed()) {
          <app-icon name="reset" />
          Try again
        } @else {
          Show {{ next() }} more
        }
      </button>

      @if (!failed()) {
        <span class="s m">{{ count() }}</span>
      }
    } @else if (endText() && total() > step()) {
      <span class="s m">{{ count() }}</span>
      <span class="s m">{{ endText() }}</span>
    }
  `,
})
export class ShowMore {
  readonly shown = input.required<number>();

  readonly total = input.required<number>();

  readonly noun = input.required<string>();

  readonly step = input(24);

  readonly busy = input(false);

  readonly failed = input(false);

  /** Said once everything is shown, such as "That’s everything." */
  readonly endText = input<string | null>(null);

  readonly more = output<void>();

  protected readonly next = computed(() => Math.min(this.step(), this.total() - this.shown()));

  protected readonly count = computed(() => {
    const [shown, total] = [this.shown(), this.total()].map((n) => groupThousands(String(n)));

    return `${shown} of ${total} ${this.noun()}`;
  });
}
