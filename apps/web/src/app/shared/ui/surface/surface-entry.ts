import { FocusTrap } from '@angular/cdk/a11y';
import { OverlayRef } from '@angular/cdk/overlay';

import { RememberedPlace } from './focus-return';
import { OpenSurface } from './open-surface';
import { SurfaceOptions } from './surface-types';

/** Set by menu.html on the fields of a step: a pick list or calendar may lie on top. */
const HOLDS_FIELDS = 'data-surface-fields';

/** One surface on the screen, with what `Surfaces` needs to place it and to take it away. */
export interface SurfaceEntry {
  surface: OpenSurface;
  options: SurfaceOptions<unknown>;
  overlayRef: OverlayRef;
  focusTrap: FocusTrap;
  origin: HTMLElement | null;
  place: RememberedPlace | null;
  /** The page it was opened on; null while that page is still being opened. */
  path: string | null;
}

/** Whether a new surface, opened from `origin`, leaves the one below it open. */
export function canLieOn(
  below: SurfaceEntry,
  options: SurfaceOptions<unknown>,
  origin: HTMLElement | null,
): boolean {
  const isForm = !['menu', 'list'].includes(below.surface.kind);

  if (options.keepsBelow) {
    return isForm;
  }

  const belongsToField = options.kind === 'list' || !!options.belongsToField;
  const holdsOrigin = !!origin && below.overlayRef.overlayElement.contains(origin);

  return belongsToField && holdsOrigin && (isForm || !!origin.closest(`[${HOLDS_FIELDS}]`));
}

/** Says on the control that its menu, popover or list is open, or closed again. */
export function markOrigin({ origin, surface }: SurfaceEntry, isOpen: boolean): void {
  // The box around a field is no control: the input inside it says whether its list is open.
  const isControl = !!origin?.matches('button, a, input, [role]');

  if (origin && isControl && ['menu', 'popover', 'list'].includes(surface.kind)) {
    origin.setAttribute('aria-expanded', String(isOpen));
  }
}
