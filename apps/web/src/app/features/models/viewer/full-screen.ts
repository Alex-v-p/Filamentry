import {
  DOCUMENT,
  DestroyRef,
  Injector,
  Signal,
  afterNextRender,
  inject,
  signal,
} from '@angular/core';

import { SurfaceHistory } from '../../../shared/ui/surface';

/**
 * Shows a `<dialog>` that already stands in the page over the whole screen (board G8.15). It stays
 * the same element, so the 3D view inside keeps its graphics context, and the browser itself keeps
 * the page behind out of reach. Call in an injection context.
 */
export class FullScreen {
  readonly isOpen: Signal<boolean>;

  private readonly open = signal(false);

  private readonly history = inject(SurfaceHistory);

  private readonly root = inject(DOCUMENT).documentElement;

  private release: () => void = () => undefined;

  private scrollY = 0;

  private readonly injector = inject(Injector);

  constructor(
    private readonly dialog: () => HTMLDialogElement,
    /** The button that opens it. It isn't there while it is open. */
    private readonly button: () => HTMLElement | undefined,
  ) {
    this.isOpen = this.open.asReadonly();
    inject(DestroyRef).onDestroy(() => this.leave());
  }

  enter(): void {
    if (this.open()) {
      return;
    }

    this.scrollY = window.scrollY;
    this.open.set(true);
    this.dialog().showModal();

    // The page behind doesn't scroll.
    this.root.style.overflow = 'hidden';
    this.release = this.history.hold(() => this.close());
  }

  /** Back, the cross or Escape. */
  close(): void {
    if (this.open()) {
      this.leave();
      this.dialog().close();

      // The page is where it was, with the focus on the button that is back.
      afterNextRender(
        () => {
          window.scrollTo(0, this.scrollY);
          this.button()?.focus({ preventScroll: true });
        },
        { injector: this.injector },
      );
    }
  }

  private leave(): void {
    if (this.open()) {
      this.open.set(false);
      this.root.style.overflow = '';
      this.release();
    }
  }
}
