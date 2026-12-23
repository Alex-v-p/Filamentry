import { DestroyRef, ElementRef, Signal, afterNextRender, inject, signal } from '@angular/core';

/** Turns true once the component has been on the screen, and stays so. */
export function injectOnScreen(): Signal<boolean> {
  const element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  const destroyRef = inject(DestroyRef);
  const isOnScreen = signal(false);

  afterNextRender(() => {
    if (typeof IntersectionObserver === 'undefined') {
      isOnScreen.set(true);
      return;
    }

    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        isOnScreen.set(true);
        observer.disconnect();
      }
    });

    observer.observe(element);
    destroyRef.onDestroy(() => observer.disconnect());
  });

  return isOnScreen.asReadonly();
}
