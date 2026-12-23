import { Component, computed, effect, input, output, signal } from '@angular/core';

import { Icon } from '../icon/icon';
import { groupThousands } from '../numbers/amounts';

/** A quick answer must not flash a spinner (docs/design/D0.md, "Busy"). */
const SHOW_BUSY_AFTER_MS = 300;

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
      }

      <!-- One button for both states, so that the focus stays on it. -->
      <button
        type="button"
        class="btn"
        [class.is-busy]="showsBusy()"
        [attr.aria-busy]="showsBusy() || null"
        (click)="ask()"
      >
        <span class="grid place-items-center">
          <span class="row g8 col-start-1 row-start-1" [class.opacity-0]="showsBusy()">
            @if (failed()) {
              <app-icon name="reset" />
              Try again
            } @else {
              Show {{ next() }} more
            }
          </span>

          @if (showsBusy()) {
            <span class="spin col-start-1 row-start-1" aria-hidden="true"></span>
          }
        </span>
      </button>

      @if (!failed()) {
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

  private readonly waitedLongEnough = signal(false);

  protected readonly showsBusy = computed(() => this.busy() && this.waitedLongEnough());

  constructor() {
    effect((onCleanup) => {
      this.waitedLongEnough.set(false);

      if (!this.busy()) {
        return;
      }

      const timer = setTimeout(() => this.waitedLongEnough.set(true), SHOW_BUSY_AFTER_MS);

      onCleanup(() => clearTimeout(timer));
    });
  }

  protected ask(): void {
    // A second click or Enter does nothing while busy.
    if (!this.busy()) {
      this.more.emit();
    }
  }
}
