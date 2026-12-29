/** The question on top of the form, answered first (D6, "Merging two records"). */
import { Component, DestroyRef, computed, inject, input, output, signal } from '@angular/core';
import { map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { formatGrams, sumGrams } from '../../../core/format/grams';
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

/** The two prints as they were when "Merge them" was pressed. */
interface AskedMerge {
  attempt: AttemptView;

  other: AttemptView;

  keepResult: string | null;

  /** For the focus after the questions. */
  button: HTMLElement;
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

    <table class="w-full table-fixed text-left s wrap-anywhere">
      <thead>
        <tr>
          <th class="w-1/4" scope="col"><span class="sr">Detail</span></th>
          <th class="px-1" scope="col">This record</th>
          <th class="px-1" scope="col">Other record</th>
        </tr>
      </thead>

      <tbody>
        @for (row of rows(); track row.label) {
          <tr class="align-top">
            <th class="m font-normal" scope="row">{{ row.label }}</th>
            <td class="px-1">{{ row.mine }}</td>
            <td class="px-1">{{ row.other }}</td>
          </tr>
        }
      </tbody>
    </table>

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

  /** "They're two prints", with the other one: the form reads the print again. */
  readonly keptApart = output<string>();

  readonly merged = output<Merged>();

  private readonly api = inject(ApiClient);

  private readonly actions = inject(SaveActions);

  private readonly surfaces = inject(Surfaces);

  private readonly messages = inject(SavedMessages);

  /** Also while nobody knows whether an answer was saved: both buttons wait for it. */
  protected readonly isBusy = signal(false);

  private isClosed = false;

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
      { label: 'Filament used', mine: usedGrams(mine), other: usedGrams(other) },
    ];
  });

  constructor() {
    inject(DestroyRef).onDestroy(() => (this.isClosed = true));
  }

  protected keepApart(): void {
    const attempt = this.attempt();
    // "Try again" can come when the form already asks about another one.
    const otherId = this.question().other_attempt_id;

    void this.run({
      doing: `answering about ${this.name()}`,
      notDone: `${this.name()} isn’t changed.`,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/printer/attempts/{attempt_id}/not-the-same', {
          path: { attempt_id: attempt.id },
          body: { version: attempt.version, other_attempt_id: otherId },
          idempotencyKey,
        }),
      done: () => this.tellKeptApart(otherId),
    });
  }

  protected merge(event: Event): void {
    const other = this.other.data();

    if (other) {
      void this.askAndMerge({
        attempt: this.attempt(),
        other,
        keepResult: null,
        button: event.currentTarget as HTMLElement,
      });
    }
  }

  /** Also for "Try again" in the message: something can be typed since. */
  private async askAndMerge(asked: AskedMerge): Promise<void> {
    const { attempt, other, button } = asked;
    let { keepResult } = asked;

    if (this.isBusy() || this.isAsking) {
      return;
    }

    // A form that closed asked about what was typed when it did.
    if (!this.isClosed) {
      this.isAsking = true;

      const mayMerge = await this.mayMerge()(button);

      this.isAsking = false;

      if (!mayMerge) {
        return;
      }
    }

    if (hasResult(attempt) && hasResult(other) && !keepResult) {
      button.focus();
      keepResult =
        (await openKeepResultDialog(this.surfaces, { choices: keptChoices(attempt, other) })
          .closed) ?? null;

      if (!keepResult) {
        return;
      }
    }

    await this.run(this.mergeAction(attempt, other, keepResult), () =>
      this.askAndMerge({ ...asked, keepResult }),
    );
  }

  private mergeAction(
    attempt: AttemptView,
    other: AttemptView,
    keepResult: string | null,
  ): SaveAction<AttemptView> {
    return {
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
          this.tellKeptApart(other.id);
          return;
        }

        this.messages.withUndo('Merged into one print', this.name(), view.undo_id ?? null);
        this.messages.revision.update((count) => count + 1);

        if (!this.isClosed) {
          this.merged.emit({
            printId: view.id,
            runs: view.end === 'running' ? 'yes' : view.end === 'not_known' ? 'not-known' : 'no',
          });
        }
      },
    };
  }

  private tellKeptApart(otherId: string): void {
    if (!this.isClosed) {
      this.keptApart.emit(otherId);
    }
  }

  /** `again` is what "Try again" does in the message about a refusal. */
  private async run<Result>(
    action: SaveAction<Result>,
    again: () => Promise<void> = () => this.run(action),
  ): Promise<void> {
    if (this.isBusy()) {
      return;
    }

    this.isBusy.set(true);

    // Without an answer the action goes on: it ends with one of these two, however late.
    await this.actions.run({
      ...action,
      refusedAction: { label: 'Try again', run: () => void again() },
      done: (result) => {
        this.isBusy.set(false);

        return action.done(result);
      },
      refused: () => this.isBusy.set(false),
    });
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

function usedGrams(print: AttemptView | undefined): string {
  if (!print) {
    return 'Unknown';
  }

  if (!print.usage_lines?.length) {
    return formatGrams(print.history_grams) ?? 'Unknown';
  }

  const lines = print.usage_lines;
  const total = sumGrams(lines.map((line) => line.grams));
  const known = formatGrams(total.known);
  const hasEstimate = lines.some(
    (line) =>
      line.grams != null && (line.provenance === 'slicer' || line.provenance === 'predicted'),
  );
  const summary = known && hasEstimate ? `${known} including estimates` : known;

  if (total.unknownCount === 0) {
    return summary ?? 'Unknown';
  }

  const afterOnly = sumGrams(
    lines.map((line) => (line.grams === null ? line.after_weigh_in_g : null)),
  );
  const after = formatGrams(afterOnly.known);
  const partial = hasEstimate ? summary : summary && `${summary} known`;

  if (after !== null) {
    const minimum = `At least ${after} after weighing`;

    return partial ? `${partial}. ${minimum}, total unknown` : `${minimum}, total unknown`;
  }

  return partial ? `${partial}, total unknown` : 'Unknown';
}
