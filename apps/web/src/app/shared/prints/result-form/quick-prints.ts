import {
  EnvironmentInjector,
  Injectable,
  createEnvironmentInjector,
  inject,
  runInInjectionContext,
  signal,
} from '@angular/core';
import { firstValueFrom, forkJoin } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { FormContext } from './form-state';
import { PrintResultForms, QUICK_RESULT_PORT, type QuickResultPort } from './print-result-forms';
import { draftRequest } from './request';
import { createResultController, startingAnswers } from './result-controller';
import type { ResultAction, ResultFormInput, ResultFormOutcome } from './result-form-types';

type Outcome = ResultFormOutcome | 'repair';

/** Cards use the sheet's defaults, previews, save recovery and Undo notification. */
@Injectable({ providedIn: 'root' })
export class QuickPrints implements QuickResultPort {
  private readonly api = inject(ApiClient);
  private readonly parent = inject(EnvironmentInjector);
  private readonly pending = new Map<string, Promise<Outcome>>();

  commit(input: ResultFormInput, action: ResultAction): Promise<Outcome> {
    const id = input.use === 'log' ? (JSON.stringify(input.about) ?? 'new') : input.printId;
    const pending = this.pending.get(id);
    if (pending) {
      return pending;
    }

    const save = this.record(input, action).finally(() => this.pending.delete(id));
    this.pending.set(id, save);
    return save;
  }

  private async record(input: ResultFormInput, action: ResultAction): Promise<Outcome> {
    const choice = action === 'started' ? 'running' : action;
    let context: FormContext;
    try {
      if (input.use === 'log') {
        const draft = draftRequest(input, { ...startingAnswers(input), result: choice });
        const facts = await firstValueFrom(
          this.api.post('/api/v1/printer/attempts/draft-form', { body: draft }),
        );
        context = { input, facts, attempt: null, draft };
      } else {
        const path = { attempt_id: input.printId };
        const { facts, attempt } = await firstValueFrom(
          forkJoin({
            facts: this.api.get('/api/v1/printer/attempts/{attempt_id}/form', { path }),
            attempt: this.api.get('/api/v1/printer/attempts/{attempt_id}', { path }),
          }),
        );
        if (
          action === 'started' ||
          attempt.id !== input.printId ||
          facts.attempt_id !== attempt.id ||
          facts.version !== attempt.version ||
          (input.use === 'confirm' && !!attempt.confirmed_at && attempt.owner_result !== 'unknown')
        ) {
          return 'repair';
        }
        context = { input, facts, attempt };
      }
    } catch {
      return 'repair';
    }

    if (
      (input.version != null && input.version !== context.facts.version) ||
      (input.basis != null && input.basis !== context.facts.basis) ||
      context.facts.proposal?.result != null ||
      context.facts.proposal?.before_the_end
    ) {
      return 'repair';
    }

    const scope = createEnvironmentInjector([], this.parent);
    let outcome: Outcome = 'repair';
    try {
      const controller = runInInjectionContext(scope, () =>
        createResultController({
          context: signal(context),
          compact: true,
          areFactsCurrent: signal(true),
          saved: (value) => (outcome = value),
        }),
      );
      if (controller.form.changed() || controller.form.noAnswer()) {
        return 'repair';
      }

      controller.chooseResult(choice);
      await controller.save();
      return controller.form.noAnswer() ? { kind: 'later' } : outcome;
    } finally {
      scope.destroy();
    }
  }
}

export const QUICK_PRINT_PROVIDERS = [
  PrintResultForms,
  { provide: QUICK_RESULT_PORT, useExisting: QuickPrints },
];
