import { Component, input, output } from '@angular/core';

import type { SlotOut } from '../data/filament-types';

/**
 * One slot or the spool holder: what is in it, since when, and its button. It doesn't navigate:
 * the page says where the spool's name leads and opens the slot drawer.
 */
@Component({
  selector: 'app-slot-card',
  template: '',
})
export class SlotCard {
  readonly place = input.required<SlotOut>();

  /** For "White is right". */
  readonly printerId = input.required<string>();

  /** False: nobody knows which slot is in use now (H11.12). */
  readonly activeIsFresh = input.required<boolean>();

  /** Null without a connection problem; else when "In use" was last known (H22). */
  readonly offlineSince = input<number | null>(null);

  readonly spoolLink = input<string | null>(null);

  readonly changeRequested = output<void>();

  /** Something was saved on the card, so the page reads again. */
  readonly changed = output<void>();
}
