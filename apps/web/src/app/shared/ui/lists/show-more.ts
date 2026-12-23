import { Component, computed, input, output } from '@angular/core';

import { Icon } from '../icon/icon';
import { groupThousands } from '../numbers/amounts';

/**
 * The library's way to more: "Show 24 more" and how many are shown. The caller puts the focus on
 * the first new item.
 */
@Component({
  selector: 'app-show-more',
  imports: [Icon],
  host: { class: 'row g16 wrap justify-center' },
  template: `
    @if (shown() < total()) {
      @if (failed()) {
        <p class="s m" role="alert">More {{ noun() }} didn’t load.</p>

        <button type="button" class="btn" (click)="more.emit()">
          <app-icon name="reset" />
          Try again
        </button>
      } @else {
        <button
          type="button"
          class="btn"
          [attr.aria-busy]="busy()"
          [attr.aria-disabled]="busy()"
          (click)="ask()"
        >
          @if (busy()) {
            <span class="spin" aria-hidden="true"></span>
          }

          Show {{ next() }} more
        </button>

        <span class="s m">{{ count() }}</span>
      }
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

  readonly more = output<void>();

  protected readonly next = computed(() => Math.min(this.step(), this.total() - this.shown()));

  protected readonly count = computed(() => {
    const [shown, total] = [this.shown(), this.total()].map((n) => groupThousands(String(n)));

    return `${shown} of ${total} ${this.noun()}`;
  });

  protected ask(): void {
    // A second click or Enter does nothing while busy.
    if (!this.busy()) {
      this.more.emit();
    }
  }
}
