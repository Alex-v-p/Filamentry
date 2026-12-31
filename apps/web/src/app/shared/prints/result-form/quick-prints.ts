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
import type { QuickResultPort } from './print-result-forms';
import { draftRequest } from './request';
import { createResultController, startingAnswers } from './result-controller';
import type { ResultAction, ResultFormInput, ResultFormOutcome } from './result-form-types';
import { grams } from './words';

type Outcome = ResultFormOutcome | 'repair';

/** Cards use the sheet's defaults, previews, save recovery and Undo notification. */
@Injectable({ providedIn: 'root' })
export class QuickPrints implements QuickResultPort {
  private readonly api = inject(ApiClient);
  private readonly parent = inject(EnvironmentInjector);
  private readonly pending = new Map<string, { key: string; save: Promise<Outcome> }>();
  private readonly warnings = new WeakMap<ResultFormInput, ResultFormInput['warned']>();
  warning(input: ResultFormInput) {
    return this.warnings.get(input);
  }
  private readonly failures = new WeakMap<ResultFormInput, string>();
  reason(input: ResultFormInput): string | undefined {
    return this.failures.get(input);
  }

  commit(input: ResultFormInput, action: ResultAction): Promise<Outcome> {
    const id =
      input.use === 'log'
        ? (input.about?.plannedRunId ?? JSON.stringify(input.about) ?? 'new')
        : input.printId;
    const key = JSON.stringify([action, input]);
    const pending = this.pending.get(id);
    if (pending) {
      if (pending.key === key) return pending.save;
      this.failures.set(
        input,
        'This print is already saving. Check the saved result before changing it.',
      );
      return Promise.resolve('repair');
    }

    const save = this.record(input, action).finally(() => this.pending.delete(id));
    this.pending.set(id, { key, save });
    return save;
  }

  private async record(input: ResultFormInput, action: ResultAction): Promise<Outcome> {
    this.failures.set(
      input,
      'The print or its answers changed. Check the spool, grams and pieces before saving.',
    );
    this.warnings.delete(input);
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
    } catch (problem) {
      this.failures.set(
        input,
        (problem as { detail?: string })?.detail ||
          'Couldn’t load the print details. Check them before saving.',
      );
      return 'repair';
    }

    const starting = action === 'started' && input.use === 'log' && !!input.about?.plannedRunId;
    let notice: string | undefined;
    if (
      (input.version != null && input.version !== context.facts.version) ||
      (!starting && input.basis != null && input.basis !== context.facts.basis) ||
      context.facts.proposal?.result != null ||
      context.facts.proposal?.before_the_end
    ) {
      return 'repair';
    }

    const seen = input.displayed;
    if (starting) context.startAsShown = seen;
    if (seen) {
      const rows = context.facts.lines;
      const same = (a: string[], b: string[]) =>
        JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());
      const pieces = context.facts.parts.reduce((n, part) => n + part.copies, 0);
      const total = rows.some((row) => row.estimate_g == null)
        ? null
        : rows.reduce((n, row) => n + Math.round(Number(row.estimate_g) * 1000), 0);
      const changedSpool =
        (seen.spools?.length &&
          !same(
            seen.spools,
            rows.map((row) => row.spool?.label ?? ''),
          )) ||
        (seen.ids?.length &&
          !same(
            seen.ids,
            rows.map((row) => row.spool?.spool_id ?? ''),
          )) ||
        (seen.channels &&
          seen.ids &&
          !same(
            seen.ids.map((id, i) => JSON.stringify([id, seen.channels?.[i]])),
            rows.map((row) => JSON.stringify([row.spool?.spool_id ?? '', row.channel])),
          )) ||
        (!input.basis && seen.spools && !seen.spools.length && rows.some((row) => row.spool));
      if (changedSpool) {
        const now = rows.map((row) => row.spool?.label || 'Unknown spool').join(', ');
        const shown = seen.spools?.filter(Boolean).join(', ') || 'Unknown spool';
        notice =
          shown === now
            ? 'Started as shown. The plan now assigns the spools differently.'
            : `Started with ${shown}. The plan now shows ${now}.`;
      } else if (seen.pieces != null && seen.pieces !== pieces) {
        notice = `Started as shown. The piece count changed from ${seen.pieces} to ${pieces}.`;
      } else if (seen.grams != null && Math.round(Number(seen.grams) * 1000) !== total) {
        notice =
          total === null
            ? 'Started as shown. The plan no longer has a complete estimate.'
            : `Started as shown. The estimate changed from ${grams(seen.grams)} to ${grams(String(total / 1000))}.`;
      }
      if (notice && !starting) return 'repair';
    }
    const scope = createEnvironmentInjector([], this.parent);
    let outcome: Outcome = 'repair';
    try {
      const controller = runInInjectionContext(scope, () =>
        createResultController({
          context: signal(context),
          areFactsCurrent: signal(true),
          saved: (value) => (outcome = notice ? { ...value, notice } : value),
        }),
      );
      if (controller.form.changed() || controller.form.noAnswer()) {
        return 'repair';
      }

      controller.chooseResult(choice);
      await controller.save();
      const effect = controller.preview.effect();
      const over = effect?.spools.find((one) => one.over_by_g != null);
      if (over && effect)
        this.warnings.set(input, { basis: context.facts.basis, spools: effect.spools });
      if (over)
        this.failures.set(
          input,
          over.spool.label +
            ' · ' +
            over.before_g +
            ' g left, ' +
            over.over_by_g +
            ' g over. Check the amount before saving.',
        );
      else if (controller.form.problem())
        this.failures.set(input, controller.form.problem()!.detail);
      else if (controller.problems())
        this.failures.set(input, 'Check the highlighted answers before saving.');
      return controller.form.noAnswer() ? { kind: 'later' } : outcome;
    } finally {
      scope.destroy();
    }
  }
}
