import { Component, input, output } from '@angular/core';

import type { SlotOut } from '../data/filament-types';

/**
 * "Another colour reported" with its two buttons. On a computer it stands inside the slot card; on
 * a phone the page puts it under the four slots (H11.10, H31.12).
 */
@Component({
  selector: 'app-slot-colour-note',
  template: '',
})
export class SlotColourNote {
  readonly place = input.required<SlotOut>();

  readonly printerId = input.required<string>();

  readonly isOffline = input(false);

  readonly changeRequested = output<void>();

  /** "White is right" was saved. */
  readonly answered = output<void>();
}
