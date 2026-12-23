import { OverlayRef } from '@angular/cdk/overlay';

import { OpenSurface } from './open-surface';

/** Anything in here lies on top of every surface, and a click on it is not a click outside. */
export const ABOVE_SURFACES = '[data-above-surfaces]';

interface ClosingTarget {
  surface: OpenSurface;
  overlayRef: OverlayRef;
  origin: HTMLElement | null;
}

/** One click may close one surface only, also when that uncovers another. */
const handledClicks = new WeakSet<Event>();

/** Escape, Tab and a click outside. Only the top surface answers to a click. */
export function listenToClosing(target: ClosingTarget, isOnTop: () => boolean): void {
  const { overlayRef, surface, origin } = target;

  overlayRef.keydownEvents().subscribe((event) => handleKey(surface, event));

  // A click on the veil that closes nothing must not take the focus either.
  overlayRef.backdropElement?.addEventListener('mousedown', (event) => event.preventDefault());

  overlayRef.outsidePointerEvents().subscribe((event) => {
    const clicked = event.target as Element | null;
    const isMeant = event.type === 'click' && isOnTop() && !clicked?.closest?.(ABOVE_SURFACES);

    if (!isMeant || handledClicks.has(event)) {
      return;
    }

    handledClicks.add(event);

    const isOwnControl = !!clicked && !!origin?.contains(clicked);
    const hasClosed = surface.requestClose('outside');

    // The button of a menu closes it instead of opening it again. A surface that stays open
    // because it has a question also stops the click, such as one on a phone tab.
    if (isOwnControl || !hasClosed) {
      event.preventDefault();
      event.stopPropagation();
    }
  });
}

function handleKey(surface: OpenSurface, event: KeyboardEvent): void {
  if (event.key === 'Escape' && !event.isComposing) {
    event.preventDefault();
    event.stopPropagation();
    surface.requestClose('escape');
    return;
  }

  const isLeftWithTab = ['menu', 'list'].includes(surface.form());

  if (event.key === 'Tab' && isLeftWithTab && surface.requestClose('outside')) {
    // The focus is on the control again, so the browser goes on from there.
    event.stopPropagation();
  }
}
