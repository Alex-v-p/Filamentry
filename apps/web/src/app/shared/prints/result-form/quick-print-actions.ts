import { Component, computed, inject, input, output, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../ui/button/button';
import { formState } from './form-state';
import { PrintResultForms } from './print-result-forms';
import { draftRequest } from './request';
import { startingAnswers } from './result-controller';
import type { ResultAction, ResultFormInput, ResultFormOutcome } from './result-form-types';

@Component({
  selector: 'app-quick-print-actions',
  imports: [Button],
  host: { class: 'row g8 wrap' },
  template: `
    @if (busy()) {
      <p role="status">Saving result…</p>
    }
    <fieldset class="row wrap g8 min-w-0" [disabled]="busy() !== null || unavailable()">
      @if (summary(); as words) {
        <p class="s basis-full">Done · {{ words }}</p>
        @if (failedUsage(); as usage) {
          <p class="s basis-full">Failed · {{ usage }}</p>
        }
      }
      @if (input().use === 'log') {
        <button
          appButton
          class="min-h-11"
          [saving]="busy() === 'started'"
          (click)="save('started', $event)"
        >
          Started
        </button>
      }
      <button
        appButton
        class="min-h-11"
        [saving]="busy() === 'good'"
        (click)="save('good', $event)"
      >
        {{ reported() ? 'Confirm good' : 'Done' }}
      </button>
      <button
        appButton
        class="min-h-11"
        [saving]="busy() === 'failed'"
        (click)="save('failed', $event)"
      >
        {{ reported() ? 'Confirm failed' : 'Failed' }}
      </button>
      @if (reported()) {
        <button
          appButton
          class="min-h-11"
          [saving]="busy() === 'unknown'"
          (click)="save('unknown', $event)"
        >
          Save with result open
        </button>
      }
      <button appButton class="min-h-11" (click)="save('change', $event)">Change</button>
    </fieldset>
  `,
})
export class QuickPrintActions {
  readonly input = input.required<ResultFormInput>();
  readonly reported = input(false);
  readonly preview = input<string>();
  readonly changed = output<void>();
  readonly completed = output<ResultFormOutcome>();
  readonly unavailable = input(false);

  private readonly forms = inject(PrintResultForms);
  private readonly api = inject(ApiClient);
  private readonly facts = createResource({
    params: () => (this.reported() || this.preview() !== undefined ? undefined : this.input()),
    load: (subject) =>
      subject.use === 'log'
        ? this.api.post('/api/v1/printer/attempts/draft-form', {
            body: draftRequest(subject, startingAnswers(subject)),
          })
        : this.api.get('/api/v1/printer/attempts/{attempt_id}/form', {
            path: { attempt_id: subject.printId },
          }),
  });

  protected readonly summary = computed(() => {
    const preview = this.preview();
    if (preview !== undefined) {
      return preview;
    }

    const input = this.input();
    const facts = this.facts.data();
    if (!facts || this.reported()) {
      return '';
    }
    const parts = facts.parts.reduce((sum, part) => sum + part.copies, 0);
    const pieces = parts ? [parts === 1 ? '1 good piece' : parts + ' good pieces'] : [];
    const { lines } = formState(
      {
        input,
        facts: { ...facts, proposal: facts.proposal?.result ? facts.proposal : null },
        attempt: null,
      },
      { ...startingAnswers(input), result: 'good' },
    );
    const use = lines.map(({ state }) => {
      const amount = state.grams
        ? (state.isSlicerValue ? '≈' : '') + state.grams + ' g'
        : 'Grams unknown';
      return amount + ' · ' + (state.spool?.label ?? 'Unknown spool');
    });
    return [...pieces, ...use].join(' · ');
  });

  protected readonly failedUsage = computed(() => {
    const facts = this.facts.data();
    const input = this.input();
    if (!facts || this.reported()) return '';
    const { lines } = formState(
      { input, facts: { ...facts, proposal: null }, attempt: null },
      { ...startingAnswers(input), result: 'failed' },
    );
    return lines
      .map(
        ({ state }) =>
          (state.grams ? state.grams + ' g' : 'grams unknown') +
          ' · ' +
          (state.spool?.label ?? 'Unknown spool'),
      )
      .join(' · ');
  });

  protected readonly busy = signal<ResultAction | 'change' | null>(null);

  protected async save(action: ResultAction | 'change', event: Event): Promise<void> {
    if (this.busy() || this.unavailable()) {
      return;
    }

    const origin = event.currentTarget as HTMLElement;
    const input = this.input();
    const facts = this.facts.data();
    const seen = facts
      ? { ...input, basis: facts.basis, version: input.version ?? facts.version ?? undefined }
      : input;
    this.busy.set(action);
    try {
      const result =
        action === 'change'
          ? await this.forms.open(this.input(), origin)
          : await this.forms.commit(seen, action, origin);
      if (result.kind !== 'cancelled') {
        this.completed.emit(result);
        this.changed.emit();
      }
    } finally {
      this.busy.set(null);
    }
  }
}
