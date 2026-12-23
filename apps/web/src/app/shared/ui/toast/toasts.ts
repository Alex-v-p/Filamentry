import { Overlay, OverlayRef, PositionStrategy } from '@angular/cdk/overlay';
import { ComponentPortal } from '@angular/cdk/portal';
import { ViewportRuler } from '@angular/cdk/scrolling';
import { DOCUMENT, Injectable, effect, inject } from '@angular/core';

import { RememberedPlace, rememberPlace } from '../surface/focus-return';
import { PhoneForm } from '../surface/phone-form';
import { phoneTabsHeight } from '../surface/phone-frame';
import { ToastQueue } from './toast-queue';
import { Toast, ToastOptions } from './toast-types';
import { ToastView } from './toast-view';

const ABOVE_WINDOW_EDGE_PX = 32;

const ABOVE_TABS_PX = 16;

/** The overlays of the CDK have z-index 1000. */
const LAYER_ABOVE_SURFACES = '1001';

/** Short messages at the bottom of the window. They stay when the page changes. */
@Injectable({ providedIn: 'root' })
export class Toasts {
  private readonly document = inject(DOCUMENT);

  private readonly overlay = inject(Overlay);

  private readonly phoneForm = inject(PhoneForm);

  private readonly queue = inject(ToastQueue);

  private overlayRef: OverlayRef | null = null;

  private nextId = 1;

  constructor() {
    const place = () => this.overlayRef?.updatePositionStrategy(this.position());

    inject(ViewportRuler).change().subscribe(place);

    effect(() => {
      // The phone tabs may have come or gone since the last toast.
      this.queue.current();
      this.phoneForm.isPhone();
      place();
    });
  }

  /** It worked, and the result isn't visible: 5 s. With an action such as Undo: 10 s. */
  success(text: string, options: ToastOptions = {}): void {
    this.add('success', text, options);
  }

  /** It didn't work and there is no form to say so. Stays until it is closed. */
  error(text: string, options: ToastOptions = {}): void {
    this.add('error', text, options);
  }

  private add(tone: Toast['tone'], text: string, options: ToastOptions): void {
    this.overlayRef ??= this.createOverlay();
    this.queue.add({
      id: this.nextId++,
      tone,
      text,
      action: options.action,
      place: placeOf(options.about),
    });
  }

  private createOverlay(): OverlayRef {
    const overlayRef = this.overlay.create({
      positionStrategy: this.position(),
      maxWidth: 'min(480px, calc(100vw - 32px))',
      usePopover: false,
      disableAnimations: true,
      // A toast belongs to no page.
      disposeOnNavigation: false,
    });

    overlayRef.attach(new ComponentPortal(ToastView));
    overlayRef.hostElement.style.zIndex = LAYER_ABOVE_SURFACES;
    overlayRef.hostElement.setAttribute('data-above-surfaces', '');

    return overlayRef;
  }

  private position(): PositionStrategy {
    const bottom = this.phoneForm.isPhone()
      ? phoneTabsHeight(this.document) + ABOVE_TABS_PX
      : ABOVE_WINDOW_EDGE_PX;

    return this.overlay.position().global().centerHorizontally().bottom(`${bottom}px`);
  }
}

/** At once: the item may leave its list before the toast is even drawn. */
function placeOf(about: ToastOptions['about']): RememberedPlace | null {
  return about instanceof HTMLElement ? rememberPlace(about) : (about ?? null);
}
