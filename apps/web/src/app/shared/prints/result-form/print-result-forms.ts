import { Injectable, inject } from '@angular/core';

import { Surfaces } from '../../ui/surface';
import { ResultFormDrawer } from './result-form-drawer';
import type { ResultFormInput, ResultFormOutcome } from './result-form-types';

/**
 * Opens the result form as a drawer. The caller says where the focus returns (`origin`) and reads
 * its own data again after the outcome.
 */
@Injectable({ providedIn: 'root' })
export class PrintResultForms {
  private readonly surfaces = inject(Surfaces);

  async open(input: ResultFormInput, origin: HTMLElement): Promise<ResultFormOutcome> {
    const drawer = this.surfaces.open<ResultFormDrawer, ResultFormInput, ResultFormOutcome>(
      ResultFormDrawer,
      { kind: 'drawer', title: titleBeforeLoading(input), origin, data: input },
    );
    const outcome = await drawer.closed;

    // Closed without saving, with the cross, Escape or Back.
    return outcome ?? { kind: input.use === 'confirm' ? 'later' : 'cancelled' };
  }
}

function titleBeforeLoading(input: ResultFormInput): string {
  if (input.use === 'log') {
    return 'Log a print';
  }

  return input.use === 'change' ? 'Change this print' : 'Confirm print';
}
