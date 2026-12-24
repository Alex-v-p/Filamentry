import { Component, input, output } from '@angular/core';

import type { WeighResult } from '../data/filament-types';

/** The print whose result form opened the panel (H5.12, H5.13). It isn't asked about. */
export interface WeighForPrint {
  attemptId: string;
}

export interface WeighButtonWords {
  save: string;

  cancel: string;
}

/**
 * Weighing one spool: the weight, the result, the question and the buttons (A14, H5 to H7, H17).
 * It saves by itself and doesn't navigate, so a drawer and a print's form can both hold it.
 */
@Component({
  selector: 'app-weigh-panel',
  template: '',
})
export class WeighPanel {
  /** Null: the spool the server suggests. */
  readonly spoolId = input<string | null>(null);

  /** With a print there is no "Save and weigh next". */
  readonly print = input<WeighForPrint | null>(null);

  /** Null: the panel's own words. */
  readonly buttonWords = input<WeighButtonWords | null>(null);

  readonly note = input<string | null>(null);

  /** Each weighing that was stored; with "Save and weigh next" the panel stays. */
  readonly saved = output<WeighResult>();

  /** Nothing left to weigh here: close the drawer. */
  readonly finished = output<void>();

  /** The second button. The holder asks first when something was typed. */
  readonly cancelled = output<void>();
}
