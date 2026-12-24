import { Component } from '@angular/core';

import { SurfaceFrame, SurfaceRef, Surfaces, injectSurface } from '../../../shared/ui/surface';

export interface EmptyWeightData {
  spoolId: string;

  /** The button that opened it, which gets the focus back. */
  origin?: HTMLElement;
}

export interface EmptyWeightSaved {
  tareG: string;
}

/** The weight of the empty spool (H18.8, H18.19, H31.10). It saves at once. */
@Component({
  selector: 'app-empty-weight-dialog',
  imports: [SurfaceFrame],
  template: '<app-surface-frame />',
})
export class EmptyWeightDialog {
  protected readonly surface = injectSurface<EmptyWeightData, EmptyWeightSaved>();
}

/** May lie on the weigh drawer, which keeps what was typed. `closed` is undefined without a save. */
export function openEmptyWeightDialog(
  surfaces: Surfaces,
  data: EmptyWeightData,
): SurfaceRef<EmptyWeightSaved> {
  return surfaces.open<EmptyWeightDialog, EmptyWeightData, EmptyWeightSaved>(EmptyWeightDialog, {
    kind: 'dialog',
    title: 'Empty weight',
    origin: data.origin,
    keepsBelow: true,
    data,
  });
}
