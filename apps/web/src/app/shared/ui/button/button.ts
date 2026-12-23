import {
  Component,
  booleanAttribute,
  computed,
  effect,
  inject,
  input,
  signal,
} from '@angular/core';

import { ActionsHold } from './actions-hold';
import { blockClicksWhile } from './block-clicks';

export type ButtonKind = 'normal' | 'primary' | 'quiet' | 'danger';

const KIND_CLASS: Record<ButtonKind, string> = {
  normal: '',
  primary: 'pri',
  quiet: 'quiet',
  danger: 'danger',
};

const SHOW_BUSY_AFTER_MS = 300;

/**
 * Every button of the app (P1). It stays a native button.
 *
 * - `busy` blocks further clicks at once and shows the ring after 300 ms; `saving` shows it at once.
 *   The button keeps its width and its focus.
 * - `unavailable` is for a condition outside the form. Point `reasonId` at the text beside it.
 * - Among the actions of a selection it also waits while nothing is selected.
 */
@Component({
  selector: 'button[appButton]',
  host: {
    class: 'btn',
    '[class]': 'kindClass()',
    '[class.sm]': 'small()',
    '[class.icon]': 'icon()',
    '[attr.type]': 'type()',
    '[attr.aria-disabled]': 'unavailable() || waits() || showsBusy() || null',
    '[attr.aria-busy]': 'showsBusy() || null',
    '[attr.aria-describedby]': 'describedBy()',
    // Tells the holder to leave this button's attributes alone.
    '[attr.data-waits-itself]': "hold ? '' : null",
  },
  template: `
    <!-- The words and the busy words lie on top of each other: the wider one sets the width. -->
    <span class="grid place-items-center">
      <span
        class="col-start-1 row-start-1 flex items-center gap-2"
        [class.invisible]="showsBusy() && busyText() !== null"
        [class.opacity-0]="showsBusy() && busyText() === null"
      >
        <ng-content />
      </span>

      @if (showsBusy()) {
        <span class="col-start-1 row-start-1 flex items-center gap-2">
          <span class="spin" aria-hidden="true"></span>

          @if (busyText() !== null) {
            <span [class.sr]="icon()">{{ busyText() }}</span>
          }
        </span>
      }
    </span>
  `,
})
export class Button {
  readonly kind = input<ButtonKind>('normal');

  readonly small = input(false, { transform: booleanAttribute });

  /** Only an icon inside; the button then needs an `aria-label`. */
  readonly icon = input(false, { transform: booleanAttribute });

  readonly type = input<'button' | 'submit'>('button');

  readonly busy = input(false);

  readonly saving = input(false);

  /** What it is doing: "Saving", "Opening". With `null` only the ring shows; the name stays. */
  readonly busyText = input<string | null>('Saving');

  readonly unavailable = input(false);

  readonly reasonId = input<string | null>(null);

  protected readonly kindClass = computed(() => KIND_CLASS[this.kind()]);

  protected readonly hold = inject(ActionsHold, { optional: true });

  protected readonly waits = computed(() => Boolean(this.hold?.waitReasonId()));

  // The button's own reason comes first.
  protected readonly describedBy = computed(() =>
    this.unavailable() ? this.reasonId() : (this.hold?.waitReasonId() ?? null),
  );

  private readonly waitedLongEnough = signal(false);

  protected readonly showsBusy = computed(
    () => this.saving() || (this.busy() && this.waitedLongEnough()),
  );

  constructor() {
    blockClicksWhile(() => this.busy() || this.saving() || this.unavailable() || this.waits());

    effect((onCleanup) => {
      this.waitedLongEnough.set(false);

      if (!this.busy()) {
        return;
      }

      const timer = setTimeout(() => this.waitedLongEnough.set(true), SHOW_BUSY_AFTER_MS);

      onCleanup(() => clearTimeout(timer));
    });
  }
}
