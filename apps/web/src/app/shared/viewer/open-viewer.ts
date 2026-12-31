import { InjectionToken } from '@angular/core';

import type { ViewerStart } from './viewer-engine';
import type { ViewerOptions } from './viewer-types';

/** Fetches three.js on first use and attaches a viewer to the canvas. */
export async function openViewer(
  canvas: HTMLCanvasElement,
  options: ViewerOptions,
): Promise<ViewerStart> {
  const { createViewer } = await import('./viewer-engine');

  return createViewer(canvas, options);
}

/** Tests put an engine without a graphics card here. */
export const OPEN_VIEWER = new InjectionToken<typeof openViewer>('OPEN_VIEWER', {
  providedIn: 'root',
  factory: () => openViewer,
});
