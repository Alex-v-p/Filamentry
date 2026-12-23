import {
  ConnectedPosition,
  Overlay,
  OverlayRef,
  OverlaySizeConfig,
  PositionStrategy,
} from '@angular/cdk/overlay';

import { demoStripHeight, phoneTabsHeight } from './phone-frame';
import { SurfaceForm, SurfaceKind } from './surface-types';

const GAP_PX = 6;

const WINDOW_EDGE_PX = 16;

/** Longer menus and lists scroll inside. */
const HIGHEST_PART_OF_WINDOW = 0.6;

/** In a very low window a surface rather covers its control than show less than this. */
const LOWEST_ROOM_PX = 160;

const LIST_MIN_WIDTH_PX = 240;

const DEFAULT_WIDTH_PX: Record<Exclude<SurfaceKind, 'list'>, number> = {
  menu: 260,
  popover: 320,
  drawer: 480,
  dialog: 480,
};

/** Below the control and lined up with its nearest edge; above it when there is no room below. */
const BESIDE_CONTROL: ConnectedPosition[] = [
  { originX: 'start', originY: 'bottom', overlayX: 'start', overlayY: 'top', offsetY: GAP_PX },
  { originX: 'end', originY: 'bottom', overlayX: 'end', overlayY: 'top', offsetY: GAP_PX },
  { originX: 'start', originY: 'top', overlayX: 'start', overlayY: 'bottom', offsetY: -GAP_PX },
  { originX: 'end', originY: 'top', overlayX: 'end', overlayY: 'bottom', offsetY: -GAP_PX },
];

export interface SurfacePlace {
  kind: SurfaceKind;
  form: SurfaceForm;
  origin: HTMLElement | null;
  width: number | undefined;
}

/** Puts the overlay where its form belongs. Also moves one that is already open. */
export function placeSurface(
  overlay: Overlay,
  overlayRef: OverlayRef,
  place: SurfacePlace,
  document: Document,
): void {
  const isAnchored = ['menu', 'popover', 'list'].includes(place.form);

  overlayRef.updatePositionStrategy(positionFor(overlay, place, document));
  overlayRef.updateSize(sizeFor(place, document));
  overlayRef.updateScrollStrategy(
    isAnchored ? overlay.scrollStrategies.reposition() : overlay.scrollStrategies.block(),
  );

  if (isAnchored) {
    fitBesideControl(overlayRef, place.origin, document);
  }

  const backdrop = overlayRef.backdropElement;

  if (backdrop) {
    // Menus have no veil: a click beside them reaches the page.
    backdrop.style.display = isAnchored || place.form === 'page' ? 'none' : '';
  }

  overlayRef.updatePosition();
}

/** Between the demo strip and the phone tabs, which can both come and go. */
export function fitFullPage(overlayRef: OverlayRef, document: Document): void {
  overlayRef.updateSize(fullPageSize(document));
}

/** At most 60 % of the window, and never more than fits on one side of the control. */
export function fitBesideControl(
  overlayRef: OverlayRef,
  origin: HTMLElement | null,
  document: Document,
): void {
  const windowHeight = document.documentElement.clientHeight;
  const control = origin?.getBoundingClientRect();
  const taken = GAP_PX + WINDOW_EDGE_PX;
  const besideControl = control
    ? Math.max(windowHeight - control.bottom, control.top) - taken
    : windowHeight;
  const room = Math.min(
    windowHeight * HIGHEST_PART_OF_WINDOW,
    Math.max(besideControl, LOWEST_ROOM_PX),
  );

  overlayRef.overlayElement.style.setProperty('--surface-room', `${Math.floor(room)}px`);
}

function positionFor(overlay: Overlay, place: SurfacePlace, document: Document): PositionStrategy {
  const position = overlay.position();

  switch (place.form) {
    case 'sheet':
      return position.global().bottom('0').left('0');

    case 'page':
      return position
        .global()
        .top(`${demoStripHeight(document)}px`)
        .left('0');

    case 'drawer':
      return position.global().top('0').right('0');

    case 'dialog':
      return position.global().centerHorizontally().centerVertically();

    default:
      if (!place.origin) {
        return position.global().centerHorizontally().centerVertically();
      }

      return position
        .flexibleConnectedTo(place.origin)
        .withPositions(BESIDE_CONTROL)
        .withFlexibleDimensions(false)
        .withViewportMargin(WINDOW_EDGE_PX)
        .withPush(true);
  }
}

function sizeFor(place: SurfacePlace, document: Document): OverlaySizeConfig {
  if (place.form === 'sheet') {
    return { width: '100%', maxWidth: '100%', height: undefined };
  }

  if (place.form === 'page') {
    return fullPageSize(document);
  }

  return {
    width: place.width ?? defaultWidth(place),
    maxWidth: place.form === 'drawer' ? '100%' : `calc(100vw - ${2 * WINDOW_EDGE_PX}px)`,
    height: place.form === 'drawer' ? '100%' : undefined,
  };
}

function fullPageSize(document: Document): OverlaySizeConfig {
  const taken = demoStripHeight(document) + phoneTabsHeight(document);

  return { width: '100%', maxWidth: '100%', height: `calc(100% - ${taken}px)` };
}

function defaultWidth(place: SurfacePlace): number {
  if (place.kind !== 'list') {
    return DEFAULT_WIDTH_PX[place.kind];
  }

  const fieldWidth = place.origin?.getBoundingClientRect().width ?? 0;

  return Math.max(LIST_MIN_WIDTH_PX, fieldWidth);
}
