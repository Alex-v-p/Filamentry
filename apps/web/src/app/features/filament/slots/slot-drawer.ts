import { Component } from '@angular/core';

import { SurfaceFrame, SurfaceRef, Surfaces, injectSurface } from '../../../shared/ui/surface';
import type { SlotAddress } from '../data/filament-types';

export interface SlotDrawerData {
  slot: SlotAddress;
}

/** "Change a slot" (H8, H9, H27). */
@Component({
  selector: 'app-slot-drawer',
  imports: [SurfaceFrame],
  template: '<app-surface-frame />',
})
export class SlotDrawer {
  protected readonly surface = injectSurface<SlotDrawerData>();
}

export function openSlotDrawer(surfaces: Surfaces, data: SlotDrawerData): SurfaceRef<void> {
  const title = data.slot === 'holder' ? 'Load the spool holder' : 'Change a slot';

  return surfaces.open<SlotDrawer, SlotDrawerData>(SlotDrawer, { kind: 'drawer', title, data });
}
