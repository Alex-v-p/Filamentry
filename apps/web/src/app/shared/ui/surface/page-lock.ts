import { OverlayRef } from '@angular/cdk/overlay';

import { OpenSurface } from './open-surface';
import { phoneTabs } from './phone-frame';
import { ABOVE_SURFACES } from './surface-closing';

interface LockingSurface {
  surface: OpenSurface;
  overlayRef: OverlayRef;
}

/** Keeps the page behind a drawer, dialog or sheet out of reach. */
export class PageLock {
  private unlock: () => void = () => undefined;

  constructor(private readonly document: Document) {}

  /** Call after every change of the open surfaces, given from back to front. */
  update(surfaces: readonly LockingSurface[]): void {
    this.unlock();
    this.unlock = () => undefined;

    const firstUsable = surfaces.map(({ surface }) => surface.isModal()).lastIndexOf(true);

    if (firstUsable < 0) {
      return;
    }

    const usable: Element[] = surfaces
      .slice(firstUsable)
      .flatMap(({ overlayRef }) => [overlayRef.hostElement, overlayRef.backdropElement])
      .filter((element) => element !== null);
    const tabs = phoneTabs(this.document);

    if (tabs && surfaces[firstUsable].surface.form() === 'page') {
      usable.push(tabs);
    }

    const others = this.document.querySelectorAll(
      `${ABOVE_SURFACES}, .cdk-live-announcer-element, .cdk-describedby-message-container`,
    );

    this.unlock = makeInertExcept(this.document, [...usable, ...others]);
  }
}

/**
 * Makes everything outside the given elements inert: it can't be clicked, focused or read out.
 * Returns the function that undoes it.
 */
function makeInertExcept(document: Document, usable: readonly Element[]): () => void {
  const changed: Element[] = [];

  const visit = (parent: Element) => {
    for (const child of [...parent.children]) {
      if (usable.includes(child) || child.matches('script, style, link')) {
        continue;
      }

      if (usable.some((element) => child.contains(element))) {
        visit(child);
        continue;
      }

      if (!child.hasAttribute('inert')) {
        child.setAttribute('inert', '');
        changed.push(child);
      }
    }
  };

  visit(document.body);

  return () => changed.forEach((element) => element.removeAttribute('inert'));
}
