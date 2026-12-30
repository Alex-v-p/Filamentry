import { Injectable, InjectionToken, inject } from '@angular/core';

import { Surfaces } from '../../ui/surface';
import { QuickPrints } from './quick-prints';
import { ResultFormDrawer } from './result-form-drawer';
import type {
  ResultAction,
  ResultFormInput,
  ResultFormOutcome,
  ResultSheetInput,
} from './result-form-types';

export interface QuickResultPort {
  warning?(input: ResultFormInput): ResultFormInput['warned'];
  reason?(input: ResultFormInput): string | undefined;
  commit(
    input: ResultFormInput,
    action: ResultAction,
    origin: HTMLElement,
  ): Promise<ResultFormOutcome | 'repair'>;
}

export const QUICK_RESULT_PORT = new InjectionToken<QuickResultPort>('QUICK_RESULT_PORT', {
  providedIn: 'root',
  factory: () => inject(QuickPrints),
});

/** A caller supplies identity and intent. Only the result controller may decide the defaults. */
@Injectable({ providedIn: 'root' })
export class PrintResultForms {
  private readonly surfaces = inject(Surfaces);
  private readonly port = inject(QUICK_RESULT_PORT);

  async open(input: ResultFormInput, origin: HTMLElement): Promise<ResultFormOutcome> {
    const drawer = this.surfaces.open<ResultFormDrawer, ResultFormInput, ResultFormOutcome>(
      ResultFormDrawer,
      { kind: 'drawer', title: titleBeforeLoading(input), origin, data: input },
    );
    const outcome = await drawer.closed;

    return withUndo(outcome ?? { kind: input.use === 'confirm' ? 'later' : 'cancelled' });
  }

  async commit(
    input: ResultFormInput,
    action: ResultAction,
    origin: HTMLElement,
  ): Promise<ResultFormOutcome> {
    const outcome = await this.port.commit(input, action, origin);
    if (outcome !== 'repair') {
      return withUndo(outcome);
    }

    const repair: ResultSheetInput = {
      ...input,
      initialAction: action,
      warned: this.port.warning?.(input),
      repairReason: this.port.reason?.(input),
    };
    return withUndo(await this.open(repair, origin));
  }
}

function withUndo(outcome: ResultFormOutcome): ResultFormOutcome {
  if (outcome.kind === 'saved' && outcome.undo === undefined) {
    const id = outcome.undoEventId;
    return { ...outcome, undo: id ? { kind: 'printer', id } : null };
  }

  return outcome;
}

function titleBeforeLoading(input: ResultFormInput): string {
  if (input.use === 'log') {
    return 'Log a print';
  }

  return input.use === 'change' ? 'Change this print' : 'Confirm print';
}
