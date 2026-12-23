import { Component, booleanAttribute, computed, effect, input, signal } from '@angular/core';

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
 */
@Component({
  selector: 'button[appButton]',
  host: {
    class: 'btn',
    '[class]': 'kindClass()',
    '[class.sm]': 'small()',
    '[class.icon]': 'icon()',
    '[class.is-busy]': 'showsBusy()',
    '[attr.type]': 'type()',
    '[attr.aria-disabled]': 'unavailable() || showsBusy() || null',
    '[attr.aria-busy]': 'showsBusy() || null',
    '[attr.aria-describedby]': 'unavailable() ? reasonId() : null',
  },
  template: `
    <span class="grid place-items-center">
      <span class="stacked flex items-center gap-2" [class.invisible]="showsBusy()">
        <ng-content />
      </span>

      @if (showsBusy()) {
        <span class="stacked flex items-center gap-2">
          <span class="spin" aria-hidden="true"></span>
          <span [class.sr]="icon()">{{ busyText() }}</span>
        </span>
      }
    </span>
  `,
  styleUrl: './button.css',
})
export class Button {
  readonly kind = input<ButtonKind>('normal');

  readonly small = input(false, { transform: booleanAttribute });

  /** Only an icon inside; the button then needs an `aria-label`. */
  readonly icon = input(false, { transform: booleanAttribute });

  readonly type = input<'button' | 'submit'>('button');

  readonly busy = input(false);

  readonly saving = input(false);

  /** What it is doing: "Saving", "Opening". */
  readonly busyText = input('Saving');

  readonly unavailable = input(false);

  readonly reasonId = input<string | null>(null);

  protected readonly kindClass = computed(() => KIND_CLASS[this.kind()]);

  private readonly waitedLongEnough = signal(false);

  protected readonly showsBusy = computed(
    () => this.saving() || (this.busy() && this.waitedLongEnough()),
  );

  constructor() {
    blockClicksWhile(() => this.busy() || this.saving() || this.unavailable());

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
