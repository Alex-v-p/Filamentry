import { LiveAnnouncer } from '@angular/cdk/a11y';
import { Overlay } from '@angular/cdk/overlay';
import { ComponentPortal } from '@angular/cdk/portal';
import { Component, Injectable, inject, input, output } from '@angular/core';

import { Icon } from '../../shared/ui/icon/icon';

/** One above the toasts, which are one above the drawers and sheets. */
const LAYER_ABOVE_TOASTS = '1002';

/** It has no way to close it, unlike a toast, and no toast takes its place. */
@Component({
  selector: 'app-sign-in-blocked',
  imports: [Icon],
  template: `
    <div class="toast">
      <app-icon name="nolink" />

      <span class="min-w-0 break-words">{{ text() }}</span>

      <button type="button" class="shrink-0 max-md:-my-3 max-md:min-h-11" (click)="retry.emit()">
        Try again
      </button>
    </div>
  `,
})
export class SignInBlockedMessage {
  readonly text = input.required<string>();

  readonly retry = output<void>();
}

export interface ShownMessage {
  /** Read out again, with the focus on "Try again": a drawer keeps the keyboard inside itself. */
  repeat: () => void;

  close: () => void;
}

/** "Sign in again" couldn't open (docs/design/D9.md, "The window itself doesn't load"). */
@Injectable({ providedIn: 'root' })
export class SignInBlocked {
  private readonly overlay = inject(Overlay);

  private readonly announcer = inject(LiveAnnouncer);

  show(text: string, retry: () => void): ShownMessage {
    const overlayRef = this.overlay.create({
      // At the top: the buttons of a sheet are at the bottom.
      positionStrategy: this.overlay.position().global().centerHorizontally().top('16px'),
      maxWidth: 'min(480px, calc(100vw - 32px))',
      usePopover: false,
      disableAnimations: true,
      disposeOnNavigation: false,
    });
    const message = overlayRef.attach(new ComponentPortal(SignInBlockedMessage));
    const announce = () => void this.announcer.announce(`${text} Try again`, 'assertive');

    message.setInput('text', text);
    message.instance.retry.subscribe(retry);
    overlayRef.hostElement.style.zIndex = LAYER_ABOVE_TOASTS;
    // A click on it doesn't count as a click outside an open drawer.
    overlayRef.hostElement.setAttribute('data-above-surfaces', '');
    announce();

    return {
      repeat: () => {
        overlayRef.overlayElement.querySelector('button')?.focus();
        announce();
      },
      close: () => overlayRef.dispose(),
    };
  }
}
