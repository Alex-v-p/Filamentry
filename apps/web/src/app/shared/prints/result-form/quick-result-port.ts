import { Component, computed, inject, input, output, signal } from '@angular/core';

import { Button } from '../../ui/button/button';
import { PrintResultForms, QuickResultPort } from './print-result-forms';
import type {
  ResultAction,
  ResultFormFacts,
  ResultFormInput,
  ResultFormOutcome,
} from './result-form-types';

export { QUICK_RESULT_PORT, type QuickResultPort } from './print-result-forms';

/** Opt-in test double. No production provider fabricates a saved print. */
export function mockQuickResultPort(outcome: ResultFormOutcome | 'repair') {
  const calls: { input: ResultFormInput; action: ResultAction }[] = [];
  const port: QuickResultPort = {
    async commit(input, action) {
      calls.push({ input, action });
      return outcome;
    },
  };
  return { ...port, calls };
}

/** Temporary compact view for callers. Slice 1 supplies the final presentation and controller. */
@Component({
  selector: 'app-quick-result-card',
  imports: [Button],
  template: `
    <div class="col g8">
      @for (line of facts().lines; track $index) {
        <p class="s">
          {{ line.spool?.label ?? 'Unknown spool' }} ·
          @if (line.suggested_g != null) {
            {{ line.origin === 'slicer' ? '≈' : '' }}{{ line.suggested_g }} g
          } @else {
            Grams unknown
          }
        </p>
      }

      <div class="row g8 flex-wrap">
        @for (action of actions(); track action) {
          <button
            appButton
            class="min-h-11"
            [saving]="saving() === action"
            (click)="choose(action, $any($event.currentTarget))"
          >
            {{ labels[action] }}
          </button>
        }
      </div>
    </div>
  `,
})
export class QuickResultCard {
  readonly input = input.required<ResultFormInput>();
  readonly facts = input.required<ResultFormFacts>();
  readonly completed = output<ResultFormOutcome>();

  private readonly forms = inject(PrintResultForms);
  protected readonly saving = signal<ResultAction | 'change' | null>(null);
  protected readonly actions = computed<readonly (ResultAction | 'change')[]>(() =>
    this.input().use === 'log'
      ? ['good', 'failed', 'unknown', 'started', 'change']
      : ['good', 'failed', 'unknown', 'change'],
  );
  protected readonly labels = {
    good: 'Done',
    failed: 'Failed',
    unknown: 'Save with result open',
    started: 'Started',
    change: 'Change',
  };

  protected async choose(action: ResultAction | 'change', origin: HTMLElement): Promise<void> {
    if (this.saving()) {
      return;
    }

    const input = this.input();
    const facts = this.facts();
    const seen = { ...input, basis: facts.basis, version: facts.version ?? undefined };
    this.saving.set(action);

    try {
      const repair = input.use !== 'log' && facts.attempt_id !== input.printId;
      const outcome =
        action === 'change' || repair
          ? await this.forms.open(input, origin)
          : await this.forms.commit(seen, action, origin);

      this.completed.emit(outcome);
    } finally {
      this.saving.set(null);
    }
  }
}
