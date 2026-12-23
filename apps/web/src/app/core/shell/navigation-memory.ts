import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, inject } from '@angular/core';
import { Event, NavigationEnd, NavigationStart, Router } from '@angular/router';

import { focusPageTitle } from './page-title-focus';

/** How long a restored page may take to grow back to its old height. */
const RESTORE_PATIENCE_MS = 5_000;

/**
 * Keeps the scroll place per history step, and puts the focus on the title of a newly opened
 * page. A change of only the address parameters (filters, sorting) moves neither.
 */
@Injectable({ providedIn: 'root' })
export class NavigationMemory {
  private readonly router = inject(Router);

  private readonly document = inject(DOCUMENT);

  private readonly destroyRef = inject(DestroyRef);

  /** Scroll place per history step, keyed by the router's navigation id of that step. */
  private readonly places = new Map<number, number>();

  private step = 0;

  private path = '';

  private returningTo: number | null = null;

  private stopRestoring: () => void = () => {};

  private started = false;

  start(): void {
    if (this.started) {
      return;
    }

    this.started = true;

    const window = this.document.defaultView!;

    window.history.scrollRestoration = 'manual';
    this.path = pathOf(this.router.url);
    this.step =
      this.router.currentNavigation()?.id ?? this.router.lastSuccessfulNavigation()?.id ?? 1;

    const events = this.router.events.subscribe((event) => this.follow(event));

    this.destroyRef.onDestroy(() => {
      events.unsubscribe();
      this.stopRestoring();
    });
  }

  private follow(event: Event): void {
    const window = this.document.defaultView!;

    if (event instanceof NavigationStart) {
      this.stopRestoring();
      this.places.set(this.step, window.scrollY);
      this.returningTo =
        event.navigationTrigger === 'popstate' ? (event.restoredState?.navigationId ?? null) : null;
    }

    if (!(event instanceof NavigationEnd)) {
      return;
    }

    const path = pathOf(event.urlAfterRedirects);
    const isNewPage = path !== this.path;

    this.path = path;
    this.step = this.returningTo ?? event.id;

    if (this.returningTo !== null) {
      this.restore(this.places.get(this.returningTo) ?? 0);
    } else if (isNewPage) {
      window.scrollTo(0, 0);
      // After the new page has been drawn.
      setTimeout(() => focusPageTitle(this.document));
    }
  }

  /** The content may still be loading, so the place is tried again while the page grows. */
  private restore(place: number): void {
    const window = this.document.defaultView!;
    const stopOn = ['wheel', 'touchstart', 'keydown', 'pointerdown'] as const;
    const attempt = () => {
      window.scrollTo(0, place);

      if (Math.abs(window.scrollY - place) < 1) {
        this.stopRestoring();
      }
    };

    const observer =
      typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => attempt());
    const timer = setTimeout(() => this.stopRestoring(), RESTORE_PATIENCE_MS);
    const stop = () => this.stopRestoring();

    this.stopRestoring = () => {
      observer?.disconnect();
      clearTimeout(timer);
      stopOn.forEach((type) => window.removeEventListener(type, stop));
      this.stopRestoring = () => {};
    };

    stopOn.forEach((type) => window.addEventListener(type, stop, { passive: true }));
    observer?.observe(this.document.body);
    setTimeout(attempt);
  }
}

function pathOf(url: string): string {
  return url.split(/[?#]/)[0];
}
