/** Press and hold for half a second on a touch screen (D1, "Tile"). */
import { DestroyRef, Directive, ElementRef, inject, output } from '@angular/core';

const HOLD_MS = 500;

/** A finger that moves further than this is scrolling. */
const SLIP_PX = 10;

@Directive({
  selector: '[appLongPress]',
  host: {
    '(pointerdown)': 'start($event)',
    '(pointermove)': 'move($event)',
    '(pointerup)': 'stop()',
    '(pointercancel)': 'stop()',
    '(contextmenu)': 'hideBrowserMenu($event)',
  },
})
export class LongPress {
  readonly held = output<HTMLElement>({ alias: 'appLongPress' });

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private timer: ReturnType<typeof setTimeout> | undefined;

  private from = { x: 0, y: 0 };

  private wasHeld = false;

  constructor() {
    // Capture, so that it is stopped before the link below sees the click that ends a hold.
    const swallow = (event: Event) => this.swallow(event);

    this.element.addEventListener('click', swallow, true);
    inject(DestroyRef).onDestroy(() => {
      this.stop();
      this.element.removeEventListener('click', swallow, true);
    });
  }

  protected start(event: PointerEvent): void {
    this.wasHeld = false;

    if (event.pointerType !== 'touch') {
      return;
    }

    this.from = { x: event.clientX, y: event.clientY };
    this.timer = setTimeout(() => {
      this.wasHeld = true;
      this.held.emit(this.element);
    }, HOLD_MS);
  }

  protected move(event: PointerEvent): void {
    const distance = Math.hypot(event.clientX - this.from.x, event.clientY - this.from.y);

    if (distance > SLIP_PX) {
      this.stop();
    }
  }

  protected stop(): void {
    clearTimeout(this.timer);
  }

  /** Letting go after holding must not also open the model. */
  private swallow(event: Event): void {
    if (this.wasHeld) {
      event.preventDefault();
      event.stopPropagation();
      this.wasHeld = false;
    }
  }

  protected hideBrowserMenu(event: Event): void {
    if (this.wasHeld) {
      event.preventDefault();
    }
  }
}
