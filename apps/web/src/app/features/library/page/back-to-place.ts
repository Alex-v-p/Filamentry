/**
 * Back from a model puts the list where it was: the same scroll place, and the focus on the tile
 * that was opened (D1, criteria 17 and 40). Call in the page's injection context.
 */
import { DOCUMENT } from '@angular/common';
import { ElementRef, Injector, afterNextRender, effect, inject, untracked } from '@angular/core';
import { Router } from '@angular/router';

import { LibraryStore } from '../data/library-store';

export function backToPlace(): void {
  const store = inject(LibraryStore);
  const router = inject(Router);
  const document = inject(DOCUMENT);
  const injector = inject(Injector);
  const element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  const isBack = router.currentNavigation()?.trigger === 'popstate';
  const left = store.leftAt;

  element.addEventListener('click', (event) => {
    const link = (event.target as Element).closest('[data-model-link]');

    if (link) {
      store.leftAt = {
        url: router.url,
        scrollY: document.defaultView?.scrollY ?? 0,
        modelId: link.getAttribute('data-model-link'),
      };
    }
  });

  if (!isBack || !left) {
    return;
  }

  const restore = effect(() => {
    if (store.models().length === 0) {
      return;
    }

    untracked(() => {
      restore.destroy();
      store.leftAt = null;
      afterNextRender(
        () => {
          if (router.url !== left.url) {
            return;
          }

          element
            .querySelector<HTMLElement>(`[data-model-link="${left.modelId}"]`)
            ?.focus({ preventScroll: true });
          document.defaultView?.scrollTo(0, left.scrollY);
        },
        { injector },
      );
    });
  });
}
