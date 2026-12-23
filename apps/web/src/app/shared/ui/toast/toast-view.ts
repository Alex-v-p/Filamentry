import { Component, ElementRef, effect, inject, untracked } from '@angular/core';

import { Icon } from '../icon/icon';
import { RememberedPlace, focusHeading, rememberPlace } from '../surface/focus-return';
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
          <button type="button" (click)="act(toast)">{{ action.label }}</button>
        }

        @if (toast.tone === 'error') {
          <button type="button" class="flex" aria-label="Close" (click)="close(toast)">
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

  private about: RememberedPlace | null = null;

  constructor() {
    effect(() => {
      const about = this.toasts.current()?.about;

      // Remembered now: by the time the toast closes, the item may have left the list.
      untracked(() => (this.about = about ? rememberPlace(about) : null));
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
    const document = this.element.ownerDocument;
    const hadFocus = this.element.contains(document.activeElement);

    this.hasFocus = false;
    this.toasts.close(toast);

    if (!this.toasts.current()) {
      // The pointer never leaves an element that is gone.
      this.isPointedAt = false;
    }

    this.updateHold();

    if (!hadFocus) {
      return;
    }

    if (this.about) {
      this.about.restore();
    } else {
      focusHeading(document.querySelector<HTMLElement>('main h1, h1'));
    }
  }

  private updateHold(): void {
    this.toasts.hold(this.isPointedAt || this.hasFocus);
  }
}
