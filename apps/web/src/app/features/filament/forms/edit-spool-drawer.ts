import { Component } from '@angular/core';

import { SurfaceFrame, SurfaceRef, Surfaces, injectSurface } from '../../../shared/ui/surface';

export interface EditSpoolData {
  spoolId: string;

  /** The field that gets the focus. */
  field: 'price' | null;
}

/** Changing a spool's own details (H18.1 to H18.5). */
@Component({
  selector: 'app-edit-spool-drawer',
  imports: [SurfaceFrame],
  template: '<app-surface-frame />',
})
export class EditSpoolDrawer {
  protected readonly surface = injectSurface<EditSpoolData>();
}

export function openEditSpoolDrawer(surfaces: Surfaces, data: EditSpoolData): SurfaceRef<void> {
  return surfaces.open<EditSpoolDrawer, EditSpoolData>(EditSpoolDrawer, {
    kind: 'drawer',
    title: 'Edit',
    data,
  });
}
