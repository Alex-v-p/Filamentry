import { Component } from '@angular/core';

import { SurfaceFrame, SurfaceRef, Surfaces, injectSurface } from '../../../shared/ui/surface';

export interface AddSpoolData {
  /** Filled in as the name, from "Add a spool called …"; else empty. */
  name: string;
}

export interface AddedSpool {
  spoolId: string;
}

/** "Add a spool" (H4, H16, H26). */
@Component({
  selector: 'app-add-spool-drawer',
  imports: [SurfaceFrame],
  template: '<app-surface-frame />',
})
export class AddSpoolDrawer {
  protected readonly surface = injectSurface<AddSpoolData, AddedSpool>();
}

/** `closed` gives the new spool, for the drawer that asked for it. */
export function openAddSpoolDrawer(surfaces: Surfaces, data: AddSpoolData): SurfaceRef<AddedSpool> {
  return surfaces.open<AddSpoolDrawer, AddSpoolData, AddedSpool>(AddSpoolDrawer, {
    kind: 'drawer',
    title: 'Add a spool',
    data,
  });
}
