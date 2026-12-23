import { FocusMonitor } from '@angular/cdk/a11y';
import { DestroyRef, Directive, ElementRef, inject, input } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';

import { Tooltips } from './tooltips';

const HOVER_DELAY_MS = 500;

/** Time to move the pointer over the gap onto the text, which keeps it open. */
const LEAVE_DELAY_MS = 100;

/**
 * Shows the name of an icon button, or a time in full, after 500 ms on hover and at once on
 * keyboard focus; not on touch. It is never the only place for information: a button keeps its own
 * `aria-label`.
 */
@Directive({
  selector: '[appTooltip]',
  host: {
    '(pointerenter)': 'pointerEntered($event)',
    '(pointerleave)': 'pointerLeft()',
    '(click)': 'close()',
  },
})
export class Tooltip {
  readonly text = input.required<string>({ alias: 'appTooltip' });

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly tooltips = inject(Tooltips);

  /** Whoever got here with the keyboard keeps reading, wherever the pointer goes. */
  private hasKeyboardFocus = false;

  private timer: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    const focusMonitor = inject(FocusMonitor);

    focusMonitor
      .monitor(this.element)
      .pipe(takeUntilDestroyed())
      .subscribe((source) => {
        this.hasKeyboardFocus = source === 'keyboard';

        if (source === 'keyboard') {
          this.open();
        } else if (source === null) {
          this.close();
        }
      });

    inject(DestroyRef).onDestroy(() => {
      focusMonitor.stopMonitoring(this.element);
      this.close();
    });
  }

  protected pointerEntered(event: PointerEvent): void {
    if (event.pointerType === 'touch') {
      return;
    }

    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.open(), HOVER_DELAY_MS);
  }

  protected pointerLeft(): void {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      if (!this.hasKeyboardFocus && !this.tooltips.isPointedAt()) {
        this.close();
      }
    }, LEAVE_DELAY_MS);
  }

  protected close(): void {
    clearTimeout(this.timer);
    this.tooltips.hide(this.element);
  }

  private open(): void {
    clearTimeout(this.timer);
    this.tooltips.show(this.element, this.text());
  }
}
