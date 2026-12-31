import { Overlay, OverlayRef, PositionStrategy } from '@angular/cdk/overlay';
import { ComponentPortal } from '@angular/cdk/portal';
import { ViewportRuler } from '@angular/cdk/scrolling';
import { DOCUMENT, DestroyRef, Injectable, effect, inject } from '@angular/core';

import { RememberedPlace, rememberPlace } from '../surface/focus-return';
import { PhoneForm } from '../surface/phone-form';
import { phoneTabsHeight } from '../surface/phone-frame';
import { ToastQueue } from './toast-queue';
import { Toast, ToastAction, ToastOptions } from './toast-types';
import { ToastView } from './toast-view';

const ABOVE_WINDOW_EDGE_PX = 32;

const ABOVE_TABS_PX = 16;

const ABOVE_SELECTION_BAR_PX = 16;

const SELECTION_BAR = 'app-selection-bar [role=region]';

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
    const stopWatching = this.watchSelectionBar(place);

    inject(ViewportRuler).change().subscribe(place);

    effect(() => {
      // The phone tabs may have come or gone since the last toast.
      this.queue.current();
      this.phoneForm.isPhone();
      place();
    });

    inject(DestroyRef).onDestroy(stopWatching);
  }

  /** It worked, and the result isn't visible: 5 s. With an action such as Undo: 10 s. */
  success(text: string, options: ToastOptions = {}): void {
    this.add('success', text, options);
  }

  /** It didn't work and there is no form to say so. Stays until it is closed. */
  error(text: string, options: ToastOptions = {}): void {
    this.add('error', text, options);
  }

  /**
   * It got no answer, so nobody knows whether it worked. Stays until its own result comes: show
   * that with `inPlaceOf`, or `close` it, with the id this returns.
   */
  noAnswer(text: string, options: ToastOptions = {}): number {
    return this.add('no-answer', text, options);
  }

  /** It worked after all: an older error about the same thing is no longer true. */
  worked(subject: string): void {
    this.queue.closeError(subject);
  }

  /** Closes this one, if it is still in view. */
  close(id: number): void {
    this.queue.close({ id });
  }

  /** Something typed isn't saved. Steps aside for every other message; null takes it away. */
  setUnsaved(message: { text: string; action: ToastAction; askToClose: () => void } | null): void {
    if (!message) {
      this.queue.setLasting(null);
      return;
    }

    this.overlayRef ??= this.createOverlay();
    this.queue.setLasting({ id: this.nextId++, tone: 'unsaved', place: null, ...message });
  }

  private add(tone: Toast['tone'], text: string, options: ToastOptions): number {
    const id = this.nextId++;

    this.overlayRef ??= this.createOverlay();
    this.queue.add(
      {
        id,
        tone,
        text,
        action: options.action,
        secondary: options.secondary,
        place: placeOf(options.about),
        subject: options.subject,
      },
      options.inPlaceOf,
    );

    return id;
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
    const aboveEdge = this.phoneForm.isPhone()
      ? phoneTabsHeight(this.document) + ABOVE_TABS_PX
      : ABOVE_WINDOW_EDGE_PX;
    const bottom = Math.max(aboveEdge, this.aboveSelectionBar());

    return this.overlay.position().global().centerHorizontally().bottom(`${bottom}px`);
  }

  /** 0 without a bar at the bottom of the window. A bar that scrolls with the page counts not. */
  private aboveSelectionBar(): number {
    const window = this.document.defaultView;
    const bar = this.document.querySelector<HTMLElement>(SELECTION_BAR);

    if (!window || !bar || !['fixed', 'sticky'].includes(window.getComputedStyle(bar).position)) {
      return 0;
    }

    return window.innerHeight - bar.getBoundingClientRect().top + ABOVE_SELECTION_BAR_PX;
  }

  /** Selecting can start or end while a toast is in view. */
  private watchSelectionBar(place: () => void): () => void {
    let hadBar = false;

    const observer = new MutationObserver(() => {
      const hasBar =
        this.queue.current() !== null && this.document.querySelector(SELECTION_BAR) !== null;

      if (hasBar !== hadBar) {
        hadBar = hasBar;
        place();
      }
    });

    observer.observe(this.document.body, { childList: true, subtree: true });

    return () => observer.disconnect();
  }
}

/** At once: the item may leave its list before the toast is even drawn. */
function placeOf(about: ToastOptions['about']): RememberedPlace | null {
  return about instanceof HTMLElement ? rememberPlace(about) : (about ?? null);
}
