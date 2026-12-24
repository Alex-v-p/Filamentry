import { Component } from '@angular/core';

import { SurfaceFrame, SurfaceRef, Surfaces, injectSurface } from '../../../shared/ui/surface';

export interface WeighDrawerData {
  /** Null: the spool the server suggests. */
  spoolId: string | null;
}

/** The weigh panel as a drawer, a page on a phone. */
@Component({
  selector: 'app-weigh-drawer',
  imports: [SurfaceFrame],
  template: '<app-surface-frame />',
})
export class WeighDrawer {
  protected readonly surface = injectSurface<WeighDrawerData>();
}

export function openWeighDrawer(surfaces: Surfaces, data: WeighDrawerData): SurfaceRef<void> {
  return surfaces.open<WeighDrawer, WeighDrawerData>(WeighDrawer, {
    kind: 'drawer',
    title: 'Weigh a spool',
    data,
  });
}
