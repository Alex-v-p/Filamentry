import { DOCUMENT, Location } from '@angular/common';
import { DestroyRef, Injectable, inject } from '@angular/core';
import { Event, NavigationEnd, NavigationStart, Router } from '@angular/router';

import { randomId } from '../api/random-id';
import { HistoryPlaces, Place, describeFocus, findItem } from './history-places';
import { focusPageTitle } from './page-title-focus';

/** Our key in the history entry's state; the router keeps it when it returns to the entry. */
const STEP_KEY = 'filamentryStep';

/** What a page may put the focus in when it starts, instead of leaving it for the title. */
const FIELDS = 'input, textarea, select, [contenteditable]';

/** How long a restored page may take to grow back to its old height. */
const RESTORE_PATIENCE_MS = 5_000;

/**
 * Keeps the scroll place and the focused item per history step, and puts the focus on the title
 * of a newly opened page, unless that page starts in a field. A change of only the address parameters (filters, sorting) moves
 * neither.
 */
@Injectable({ providedIn: 'root' })
export class NavigationMemory {
  private readonly router = inject(Router);

  private readonly document = inject(DOCUMENT);

  private readonly destroyRef = inject(DestroyRef);

  private readonly location = inject(Location);

  private places!: HistoryPlaces;

  /** The key of the history step on screen. */
  private step = '';

  private path = '';

  /** The key of the step that Back or Forward is going to. */
  private returningTo: string | null = null;

  /** What had the focus when the navigation began, so it belongs to the page before. */
  private focusedBefore: Element | null = null;

  private stopRestoring: () => void = () => {};

  /** The place that is still being restored, as long as the owner leaves the page alone. */
  private restoring: Place | null = null;

  private started = false;

  start(): void {
    if (this.started) {
      return;
    }

    this.started = true;

    const window = this.document.defaultView!;

    window.history.scrollRestoration = 'manual';
    this.places = new HistoryPlaces(window);
    this.path = pathOf(this.router.url);
    this.step = this.markStep();

    // Set when the page was reloaded, or reached again from another site.
    const earlier = this.places.get(this.step);

    if (earlier) {
      this.restore(earlier, false);
    }

    const onLeave = () => this.remember();
    const events = this.router.events.subscribe((event) => this.follow(event));

    window.addEventListener('pagehide', onLeave);

    this.destroyRef.onDestroy(() => {
      window.removeEventListener('pagehide', onLeave);
      events.unsubscribe();
      this.stopRestoring();
    });
  }

  private follow(event: Event): void {
    if (event instanceof NavigationStart) {
      this.remember();
      this.stopRestoring();
      this.focusedBefore = this.document.activeElement;
      this.returningTo =
        event.navigationTrigger === 'popstate' ? stepOf(event.restoredState) : null;
    }

    if (!(event instanceof NavigationEnd)) {
      return;
    }

    const path = pathOf(event.urlAfterRedirects);
    const isNewPage = path !== this.path;

    this.path = path;
    this.step = this.markStep();

    if (this.returningTo !== null) {
      const place = this.places.get(this.returningTo) ?? { scrollY: 0, item: null };

      // Filters undone by Back leave the focus where it is.
      this.restore(place, isNewPage);
    } else if (isNewPage) {
      this.document.defaultView!.scrollTo(0, 0);
      // After the new page has been drawn.
      setTimeout(() => this.focusTitle());
    }
  }

  private remember(): void {
    const onScreen = {
      scrollY: this.document.defaultView!.scrollY,
      item: describeFocus(this.document),
    };

    // A page that is still loading shows less than what the owner left.
    this.places.set(this.step, this.restoring ?? onScreen);
  }

  /** The key of the current history entry, which gets one if it has none yet. */
  private markStep(): string {
    const state = this.location.getState() as Record<string, unknown> | null;
    const known = stepOf(state);

    if (known !== null) {
      return known;
    }

    const step = randomId();

    this.location.replaceState(this.location.path(true), '', { ...state, [STEP_KEY]: step });

    return step;
  }

  /**
   * The content may still be loading, so the place and the item are tried again while the page
   * changes. Anything the owner does ends this.
   */
  private restore(place: Place, restoresFocus: boolean): void {
    const window = this.document.defaultView!;
    const stopOn = ['wheel', 'touchstart', 'keydown', 'pointerdown'] as const;
    let isFocusDue = restoresFocus;

    this.restoring = place;

    const attempt = () => {
      window.scrollTo(0, place.scrollY);

      if (isFocusDue) {
        isFocusDue = !this.focusItem(place);
      }

      if (!isFocusDue && Math.abs(window.scrollY - place.scrollY) < 1) {
        this.stopRestoring();
      }
    };

    const resizes =
      typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => attempt());
    const changes = new MutationObserver(() => attempt());
    const firstAttempt = setTimeout(attempt);
    const stop = () => this.stopRestoring();

    // The item did not come back, for example because it was archived.
    const giveUp = setTimeout(() => {
      if (isFocusDue) {
        this.focusTitle({ preventScroll: true });
      }

      this.stopRestoring();
    }, RESTORE_PATIENCE_MS);

    this.stopRestoring = () => {
      this.restoring = null;
      resizes?.disconnect();
      changes.disconnect();
      clearTimeout(firstAttempt);
      clearTimeout(giveUp);
      stopOn.forEach((type) => window.removeEventListener(type, stop));
      this.stopRestoring = () => {};
    };

    stopOn.forEach((type) => window.addEventListener(type, stop, { passive: true }));
    resizes?.observe(this.document.body);
    changes.observe(this.document.body, { childList: true, subtree: true });
  }

  /** Whether the focus has found its place. */
  private focusItem(place: Place): boolean {
    if (!place.item) {
      // Nothing to come back to: the title, as for a newly opened page.
      this.focusTitle({ preventScroll: true });

      return true;
    }

    const item = findItem(this.document, place.item);

    item?.focus({ preventScroll: true });

    return item !== null;
  }

  /** Not when the new page has already put the focus in one of its fields. */
  private focusTitle(options?: FocusOptions): void {
    const focused = this.document.activeElement;
    // A field that stays across pages, such as the search in the header, is not the new page's.
    const isInNewField = focused !== this.focusedBefore && !!focused?.matches(FIELDS);

    if (!isInNewField) {
      focusPageTitle(this.document, options);
    }
  }
}

function stepOf(state: unknown): string | null {
  const step = (state as Record<string, unknown> | null | undefined)?.[STEP_KEY];

  return typeof step === 'string' ? step : null;
}

function pathOf(url: string): string {
  return url.split(/[?#]/)[0];
}
