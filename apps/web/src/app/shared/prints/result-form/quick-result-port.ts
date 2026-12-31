import { Component, computed, inject, input, output, signal } from '@angular/core';

import { Button } from '../../ui/button/button';
import { PrintResultForms } from './print-result-forms';
import type {
  ResultAction,
  ResultFormFacts,
  ResultFormInput,
  ResultFormOutcome,
} from './result-form-types';

export { QUICK_RESULT_PORT, type QuickResultPort } from './print-result-forms';

/** Show the facts the owner is confirming and guard the save with their version. */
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

      <p class="s">Failed · {{ failure() }}</p>
      @if (saving()) {
        <p role="status">Saving result…</p>
      }
      <div class="row g8 flex-wrap">
        @for (action of actions(); track action) {
          <button
            appButton
            class="min-h-11"
            [saving]="saving() === action"
            [disabled]="!!saving()"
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
  protected readonly failure = computed(() =>
    this.facts()
      .lines.map((line) =>
        line.origin === 'measured' && line.suggested_g != null
          ? line.suggested_g + ' g measured'
          : 'Grams unknown',
      )
      .join(' · '),
  );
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
