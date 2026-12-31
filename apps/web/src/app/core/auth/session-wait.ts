import { Overlay, OverlayRef } from '@angular/cdk/overlay';
import { ComponentPortal } from '@angular/cdk/portal';
import { Component, Injectable, inject } from '@angular/core';

/** A quicker answer shows nothing, as everywhere (docs/design/D0.md, "Loading"). */
const NOTICE_AFTER_MS = 300;

@Component({
  selector: 'app-session-wait',
  template: `
    <p class="row g8" role="status">
      <span class="spin" aria-hidden="true"></span>

      Loading
    </p>
  `,
})
export class SessionWaitNotice {}

/**
 * A guard holds the first page back until the server said who is signed in. A server that is away
 * can take seconds to say so, and the screen must not stay blank meanwhile.
 */
@Injectable({ providedIn: 'root' })
export class SessionWait {
  private readonly overlay = inject(Overlay);

  async during(read: Promise<void>): Promise<void> {
    const shown: OverlayRef[] = [];
    const timer = setTimeout(() => shown.push(this.show()), NOTICE_AFTER_MS);

    try {
      await read;
    } finally {
      clearTimeout(timer);
      shown.forEach((overlayRef) => overlayRef.dispose());
    }
  }

  private show(): OverlayRef {
    const overlayRef = this.overlay.create({
      positionStrategy: this.overlay.position().global().centerHorizontally().centerVertically(),
      usePopover: false,
      disableAnimations: true,
      disposeOnNavigation: false,
    });

    overlayRef.attach(new ComponentPortal(SessionWaitNotice));

    return overlayRef;
  }
}
