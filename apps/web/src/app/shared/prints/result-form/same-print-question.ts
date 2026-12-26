/** The question on top of the form, answered first (D6, "Merging two records"). */
import { Component, computed, inject, input, output, signal } from '@angular/core';
import { map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { formatTime } from '../../../core/format/instant';
import { SaveAction, SaveActions } from '../../../core/saves/save-actions';
import { ErrorText } from '../../ui/forms';
import { Surfaces } from '../../ui/surface';
import type { AttemptView, ResultFormFacts } from './api-types';
import { KeptChoice, openKeepResultDialog } from './keep-result-dialog';
import {
  hasResult,
  mergeButtons,
  questionIntro,
  questionTitle,
  whatMergingDoes,
} from './same-print-words';
import { SavedMessages } from './saved-messages';

export interface Merged {
  printId: string;

  runs: 'yes' | 'no' | 'not-known';
}

const RESULT_NAMES: Partial<Record<string, string>> = {
  good: 'Good',
  partly_good: 'Partly good',
  failed: 'Failed',
  cancelled: 'Cancelled',
  unknown: 'Don’t know yet',
};

@Component({
  selector: 'app-same-print-question',
  imports: [ErrorText],
  host: { class: 'panel col g12 p-4' },
  template: `
    <div>
      <p class="b">{{ title() }}</p>
      <p class="s">{{ intro() }}</p>
    </div>

    <dl class="col g4 s">
      @for (row of rows(); track row.label) {
        <div class="row sp g12">
          <dt class="m">{{ row.label }}</dt>
          <dd>{{ row.mine }}</dd>
          <dd>{{ row.other }}</dd>
        </div>
      }
    </dl>

    <p class="s m">{{ consequence() }}</p>

    <div class="row g8 flex-wrap">
      <button
        type="button"
        class="btn pri sm"
        data-merge
        [attr.aria-disabled]="isBusy() || null"
        (click)="merge($event)"
      >
        {{ buttons().merge }}
      </button>

      <button
        type="button"
        class="btn sm"
        [attr.aria-disabled]="isBusy() || null"
        (click)="keepApart()"
      >
        {{ buttons().apart }}
      </button>
    </div>

    @if (error()) {
      <app-error-text role="alert">{{ error() }}</app-error-text>
    }
  `,
})
export class SamePrintQuestion {
  readonly question = input.required<NonNullable<ResultFormFacts['same_print']>>();

  readonly attempt = input.required<AttemptView>();

  readonly name = input.required<string>();

  readonly error = input<string | null>(null);

  /** Asked before anything else: merging ends this form. */
  readonly mayMerge = input.required<(origin: HTMLElement) => Promise<boolean>>();

  /** "They're two prints": the form reads the print again. */
  readonly keptApart = output<void>();

  readonly merged = output<Merged>();

  private readonly api = inject(ApiClient);

  private readonly actions = inject(SaveActions);

  private readonly surfaces = inject(Surfaces);

  private readonly messages = inject(SavedMessages);

  protected readonly isBusy = signal(false);

  /** Whether what was typed may go is being asked. */
  private isAsking = false;

  private readonly other = createResource({
    params: () => this.question().other_attempt_id,
    load: (attempt_id) =>
      this.api.get('/api/v1/printer/attempts/{attempt_id}', { path: { attempt_id } }),
  });

  protected readonly title = computed(() => questionTitle(this.question()));

  protected readonly intro = computed(() => questionIntro(this.question(), this.attempt()));

  protected readonly consequence = computed(() => whatMergingDoes(this.question()));

  protected readonly buttons = computed(() => mergeButtons(this.question()));

  protected readonly rows = computed(() => {
    const mine = this.attempt();
    const other = this.other.data();
    const time = (print: AttemptView | undefined) => {
      const from = formatTime(print?.started_at);
      const to = formatTime(print?.ended_by);

      return from && to ? `${from} to ${to}` : 'Unknown';
    };
    const result = (print: AttemptView | undefined) =>
      RESULT_NAMES[print?.owner_result ?? ''] ?? 'Unknown';

    return [
      { label: 'Name', mine: this.name(), other: other?.label ?? 'Unnamed print' },
      { label: 'Time', mine: time(mine), other: time(other) },
      { label: 'Result', mine: result(mine), other: result(other) },
    ];
  });

  protected keepApart(): void {
    const attempt = this.attempt();

    void this.run({
      doing: `answering about ${this.name()}`,
      notDone: `${this.name()} isn’t changed.`,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/printer/attempts/{attempt_id}/not-the-same', {
          path: { attempt_id: attempt.id },
          body: { version: attempt.version, other_attempt_id: this.question().other_attempt_id },
          idempotencyKey,
        }),
      done: () => this.keptApart.emit(),
    });
  }

  protected async merge(event: Event): Promise<void> {
    const button = event.currentTarget as HTMLElement;
    const attempt = this.attempt();
    const other = this.other.data();
    let keepResult: string | null = null;

    if (this.isBusy() || this.isAsking || !other) {
      return;
    }

    this.isAsking = true;

    const mayMerge = await this.mayMerge()(button);

    this.isAsking = false;

    if (!mayMerge) {
      return;
    }

    if (hasResult(attempt) && hasResult(other)) {
      button.focus();
      keepResult =
        (await openKeepResultDialog(this.surfaces, { choices: keptChoices(attempt, other) })
          .closed) ?? null;

      if (!keepResult) {
        return;
      }
    }

    await this.run({
      doing: 'merging the two prints',
      notDone: 'The two prints aren’t merged.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/printer/attempts/{attempt_id}/merge', {
          path: { attempt_id: attempt.id },
          body: {
            version: attempt.version,
            other_attempt_id: other.id,
            other_version: other.version,
            keep_result: keepResult,
          },
          idempotencyKey,
        }),
      // The stored answer only names the print and what undoes the merge.
      readStored: (result) => {
        const { id, undo_id } = result as unknown as { id: string; undo_id: string | null };

        return this.api
          .get('/api/v1/printer/attempts/{attempt_id}', { path: { attempt_id: id } })
          .pipe(map((view) => ({ ...view, undo_id })));
      },
      done: (view) => {
        if (!view) {
          this.keptApart.emit();
          return;
        }

        this.messages.withUndo('Merged into one print', this.name(), view.undo_id ?? null);
        this.messages.revision.update((count) => count + 1);
        this.merged.emit({
          printId: view.id,
          runs: view.end === 'running' ? 'yes' : view.end === 'not_known' ? 'not-known' : 'no',
        });
      },
    });
  }

  private async run<Result>(action: SaveAction<Result>): Promise<void> {
    if (this.isBusy()) {
      return;
    }

    this.isBusy.set(true);
    await this.actions.run(action);
    this.isBusy.set(false);
  }
}

/** The one saved last first: it is the one that is chosen beforehand. */
function keptChoices(first: AttemptView, second: AttemptView): KeptChoice[] {
  const savedLast = (one: AttemptView) => one.confirmed_at ?? '9999';

  return [first, second]
    .sort((a, b) => savedLast(b).localeCompare(savedLast(a)))
    .map((print) => ({
      attemptId: print.id,
      text: RESULT_NAMES[print.owner_result ?? ''] ?? 'Not counted yet',
      detail: keptDetail(print),
    }));
}

function keptDetail(print: AttemptView): string {
  const time = formatTime(print.confirmed_at);
  const how = print.origin === 'observed' ? 'You confirmed it' : 'You logged it';

  return time ? `${how} at ${time}` : `${how}, not counted yet`;
}
