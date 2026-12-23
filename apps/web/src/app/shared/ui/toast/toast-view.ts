import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  effect,
  inject,
  untracked,
} from '@angular/core';

import { Icon } from '../icon/icon';
import { RememberedPlace, focusHeading } from '../surface/focus-return';
import { ToastQueue } from './toast-queue';
import { Toast } from './toast-types';

@Component({
  selector: 'app-toast',
  imports: [Icon],
  template: `
    @if (toasts.current(); as toast) {
      <div class="toast" (keydown.escape)="escape($event, toast)">
        <app-icon [name]="toast.tone === 'error' ? 'warn' : 'check'" />

        <span class="min-w-0 break-words">{{ toast.text }}</span>

        @if (toast.action; as action) {
          <button
            type="button"
            class="max-md:-my-3 max-md:min-h-11 max-md:min-w-11"
            (click)="act(toast)"
          >
            {{ action.label }}
          </button>
        }

        @if (toast.tone === 'error') {
          <button
            type="button"
            class="flex items-center justify-center max-md:-my-3 max-md:-mr-3 max-md:min-h-11 max-md:min-w-11"
            aria-label="Close"
            (click)="close(toast)"
          >
            <app-icon name="x" />
          </button>
        }
      </div>
    }
  `,
  host: {
    '(pointerenter)': 'point(true)',
    '(pointerleave)': 'point(false)',
    '(focusin)': 'focus(true)',
    '(focusout)': 'focus(false)',
  },
})
export class ToastView {
  protected readonly toasts = inject(ToastQueue);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private isPointedAt = false;

  private hasFocus = false;

  private readonly injector = inject(Injector);

  constructor() {
    let previous: Toast | null = null;

    effect(() => {
      const current = this.toasts.current();
      const replaced = previous;

      previous = current;

      if (replaced && current && replaced !== current) {
        untracked(() => this.keepFocus(replaced));
      }
    });
  }

  protected point(isPointedAt: boolean): void {
    this.isPointedAt = isPointedAt;
    this.updateHold();
  }

  protected focus(hasFocus: boolean): void {
    this.hasFocus = hasFocus;
    this.updateHold();
  }

  protected act(toast: Toast): void {
    this.close(toast);
    toast.action?.run();
  }

  protected escape(event: Event, toast: Toast): void {
    event.stopPropagation();
    event.preventDefault();
    this.close(toast);
  }

  protected close(toast: Toast): void {
    const hadFocus = this.holdsFocus();

    this.hasFocus = false;
    this.toasts.close(toast);

    if (!this.toasts.current()) {
      // The pointer never leaves an element that is gone.
      this.isPointedAt = false;
    }

    this.updateHold();

    if (hadFocus) {
      this.returnFocus(toast);
    }
  }

  /** Another toast took its place, and the button with the focus may have gone with the old one. */
  private keepFocus(replaced: Toast): void {
    const hadFocus = this.holdsFocus();

    afterNextRender(
      () => {
        if (this.holdsFocus()) {
          return;
        }

        // Not every browser reports that a removed button lost the focus.
        this.hasFocus = false;
        this.updateHold();

        if (hadFocus) {
          this.returnFocus(replaced);
        }
      },
      { injector: this.injector },
    );
  }

  private returnFocus({ place }: Toast): void {
    if (place) {
      place.restore();
    } else {
      focusHeading(this.element.ownerDocument.querySelector<HTMLElement>('main h1, h1'));
    }
  }

  private holdsFocus(): boolean {
    return this.element.contains(this.element.ownerDocument.activeElement);
  }

  private updateHold(): void {
    this.toasts.hold(this.isPointedAt || this.hasFocus);
  }
}
