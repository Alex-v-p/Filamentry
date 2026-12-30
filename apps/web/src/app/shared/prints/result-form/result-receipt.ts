import { Component, computed, inject, input } from '@angular/core';
import { ApiClient } from '../../../core/api/api-client';
import { SaveActions } from '../../../core/saves/save-actions';
import { createResource } from '../../../core/data/resource';
import type { QueueItem } from '../../../core/api/quick-contracts';
import { RouterLink } from '@angular/router';
import { SavedMessages } from './saved-messages';
import { PrintResultForms } from './print-result-forms';
import { effectSentences, grams } from './words';

@Component({
  selector: 'app-result-receipt',
  imports: [RouterLink],
  template: `
    @if (saved(); as entry) {
      <section class="panel col g8 p-3 mb-3" aria-label="Saved result">
        <p role="status" class="b">
          {{ entry.name }} · {{ verdict() }}
          @for (part of entry.view.contents; track $index) {
            · {{ part.good ?? 'Unknown' }} of {{ part.copies }} good
          }
        </p>
        @if (!supplement()) {
          @for (line of entry.view.usage_lines; track $index) {
            <button class="btn sm self-start" (click)="change($event, 'grams', $index)">
              {{
                line.grams == null
                  ? 'Grams unknown'
                  : (line.provenance === 'manual' || line.provenance === 'measured' ? '' : '≈') +
                    grams(line.grams)
              }}
              · Change
            </button>
          }
        }
        @for (line of details(); track $index) {
          <p class="s">{{ line }}</p>
        }
        <div class="row wrap g8">
          @if (entry.effect?.plan?.still_fits === false) {
            <a class="link" routerLink="/planner">Schedule needs updating · View queue</a>
          }
          @if (entry.view.owner_result === 'failed') {
            @if (entry.view.planned_run_id && !entry.view.waiting_because) {
              <a class="link" routerLink="/planner">{{
                retry()?.retry_saved
                  ? 'Retry added'
                  : queue.data() && !retry()
                    ? 'View queue'
                    : 'Retry waiting · View queue'
              }}</a>
              @if (item(); as wish) {
                <button class="btn" (click)="removeRetry(wish)">Remove retry</button>
              }
            }
            <button class="btn" (click)="change($event, 'pieces')">Some pieces worked</button>
            <button class="btn" (click)="change($event, 'grams')">Enter grams</button>
          }
          @if (!supplement()) {
            <button class="btn" (click)="change($event)">Change</button>
            @if (entry.view.undo_id; as id) {
              <button class="btn" (click)="messages.undo(entry.name, id)">Undo</button>
            }
          }
        </div>
      </section>
    }
  `,
})
export class ResultReceipt {
  protected readonly messages = inject(SavedMessages);
  private readonly api = inject(ApiClient);
  private readonly saves = inject(SaveActions);
  protected readonly queue = createResource({
    params: () => {
      const saved = this.saved()?.view;
      return saved?.owner_result === 'failed' && saved.planned_run_id && !saved.waiting_because
        ? [saved.id, saved.version, this.messages.revision()]
        : undefined;
    },
    load: () => this.api.get('/api/v1/planner/queue/forecast'),
  });
  protected readonly retry = computed(
    () =>
      this.queue
        .data()
        ?.rows.find(
          (row) => (row as { retry_for?: string | null }).retry_for === this.saved()?.view.id,
        ) as { item_id: string; retry_saved?: boolean } | undefined,
  );
  protected readonly item = computed(() =>
    (this.queue.data() as { items?: QueueItem[] } | undefined)?.items?.find(
      (i) => i.item_id === this.retry()?.item_id,
    ),
  );
  protected removeRetry(item: QueueItem): void {
    const body = {
      operation: 'remove_retry' as const,
      version: item.version,
      failed_print_id: this.saved()!.view.id,
    };
    const changed = () => this.messages.revision.update((n) => n + 1);
    void this.saves.run({
      doing: 'removing the retry',
      notDone: 'Retry wasn’t removed.',
      send: (idempotencyKey) =>
        this.api.patch('/api/v1/planner/queue/{item_id}', {
          path: { item_id: item.item_id },
          body: body as unknown as import('../../../core/api/generated/api').components['schemas']['QueuePatch'],
          idempotencyKey,
        }),
      done: (result) => {
        changed();
        const event_id = result?.event_id;
        return {
          text: 'Retry removed',
          undo: event_id
            ? {
                doing: 'restoring the retry',
                notDone: 'Retry wasn’t restored.',
                send: (idempotencyKey) =>
                  this.api.post('/api/v1/planner/undo/{event_id}', {
                    path: { event_id },
                    idempotencyKey,
                  }),
                done: () => {
                  changed();
                },
              }
            : undefined,
        };
      },
    });
  }
  private readonly forms = inject(PrintResultForms);
  readonly modelId = input<string | null>();
  readonly printId = input<string>();
  readonly supplement = input(false);
  protected readonly grams = grams;
  protected readonly saved = computed(() => {
    const entry = this.messages.receipt();
    if (
      !entry ||
      entry.view.state === 'running' ||
      (this.modelId() && this.modelId() !== entry.view.model_id) ||
      (this.printId() && this.printId() !== entry.view.id)
    )
      return null;
    return entry;
  });
  protected readonly verdict = computed(() => {
    const entry = this.saved()!;
    if (entry.view.waiting_because === 'same_print') return 'Saved for review';
    return {
      good: 'Done',
      partly_good: 'Partly good',
      cancelled: 'Cancelled',
      failed: 'Failed',
      unknown: 'Result open',
    }[entry.view.owner_result ?? 'unknown'];
  });
  protected readonly details = computed(() => {
    const entry = this.saved()!;
    return entry.effect ? effectSentences(entry.effect, entry.view.owner_result === 'unknown') : [];
  });
  protected change(event: Event, focus?: 'pieces' | 'grams', focusLine?: number): void {
    const input = { use: 'change' as const, printId: this.saved()!.view.id, focus, focusLine };
    void this.forms.open(input, event.currentTarget as HTMLElement);
  }
}
