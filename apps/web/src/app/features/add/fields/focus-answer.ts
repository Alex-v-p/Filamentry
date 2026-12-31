import { afterNextRender, ElementRef, inject, Injector } from '@angular/core';

/** A draft flush can replace the question while Add is waiting for its answer. */
export function focusAfterRefusal(): () => void {
  const page = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  const injector = inject(Injector);

  return () => {
    afterNextRender(
      () => {
        const field = page.querySelector<HTMLElement>(
          '[aria-invalid=true], app-note[kind=bad] button, app-note[kind=bad][tabindex], app-note [noteAction]',
        );
        const question = page.querySelector<HTMLElement>(
          ':is(app-plate-per-file, app-which-plate, app-close-shape, app-project-question, app-shape-question) :is(input, button, select):enabled:not([type=hidden])',
        );
        const target = field ?? question ?? page.querySelector<HTMLElement>('[data-add-reason]');
        target?.focus({ preventScroll: true });
        target?.scrollIntoView?.({ block: 'center' });
      },
      { injector },
    );
  };
}
