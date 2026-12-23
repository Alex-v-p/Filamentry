import { DestroyRef, ElementRef, inject } from '@angular/core';

/**
 * Stops clicks, also those of Enter and Space, while `isBlocked`. The control stays focusable.
 * Capturing, so that a blocked click reaches neither the page's own handler nor the form.
 */
export function blockClicksWhile(isBlocked: () => boolean): void {
  const element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  const block = (event: Event) => {
    if (isBlocked()) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  };

  element.addEventListener('click', block, { capture: true });
  inject(DestroyRef).onDestroy(() =>
    element.removeEventListener('click', block, { capture: true }),
  );
}
