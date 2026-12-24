import { Component, input, output } from '@angular/core';

import type { SpoolRef } from '../data/filament-types';

/** Which spools are offered: those of a print that is the owner's own, of a demo print, or all. */
export type OfferedSpools = 'own' | 'demo' | 'both';

export type PickedSpool =
  { kind: 'spool'; spool: SpoolRef } | { kind: 'empty' } | { kind: 'unknown' };

/**
 * The spool field with its list (H15.4 to H15.6): the order of the Filament list, the code in every
 * row. It reads the spools itself and saves nothing.
 */
@Component({
  selector: 'app-spool-picker',
  template: '',
})
export class SpoolPicker {
  readonly spoolId = input<string | null>(null);

  readonly offers = input<OfferedSpools>('both');

  /** For a slot: also offers "Slot is empty" and "I don't know" (H15.5). */
  readonly offersSlotContents = input(false);

  readonly picked = output<PickedSpool>();

  /** "Add a spool called …", with what was typed. */
  readonly addRequested = output<string>();
}
