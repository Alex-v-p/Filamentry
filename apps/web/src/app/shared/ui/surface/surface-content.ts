import { Overlay, OverlayRef } from '@angular/cdk/overlay';
import { ComponentPortal } from '@angular/cdk/portal';
import { EnvironmentInjector, Injector, Type } from '@angular/core';

import { OpenSurface } from './open-surface';

/** Draws the content of a surface in an overlay of its own. The content can inject the surface. */
export function drawContent<Component, Data, Result>(
  component: Type<Component>,
  surface: OpenSurface<Data, Result>,
  { overlay, parent }: { overlay: Overlay; parent: EnvironmentInjector },
): OverlayRef {
  const overlayRef = overlay.create({
    hasBackdrop: true,
    backdropClass: 'veil',
    disableAnimations: true,
    // The layers of the page, the surfaces and the toast are ordered by z-index.
    usePopover: false,
  });
  const injector = Injector.create({
    parent,
    providers: [{ provide: OpenSurface, useValue: surface }],
  });
  const content = overlayRef.attach(new ComponentPortal(component, null, injector));

  // The pane is a flex box: without this the content would only be as wide as its words.
  Object.assign((content.location.nativeElement as HTMLElement).style, {
    display: 'block',
    width: '100%',
  });
  content.changeDetectorRef.detectChanges();

  return overlayRef;
}
