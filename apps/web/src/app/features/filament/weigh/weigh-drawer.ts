import { Component } from '@angular/core';

import { SurfaceFrame, SurfaceRef, Surfaces, injectSurface } from '../../../shared/ui/surface';
import { WeighPanel } from './weigh-panel';

export interface WeighDrawerData {
  /** Null: the spool the server suggests. */
  spoolId: string | null;
}

/** The weigh panel as a drawer, a page on a phone. */
@Component({
  selector: 'app-weigh-drawer',
  imports: [SurfaceFrame, WeighPanel],
  template: `
    <app-surface-frame [unsaved]="panel.unsaved()">
      <app-weigh-panel
        #panel
        [spoolId]="surface.data.spoolId"
        (finished)="surface.close()"
        (cancelled)="surface.requestClose()"
      />
    </app-surface-frame>
  `,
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
