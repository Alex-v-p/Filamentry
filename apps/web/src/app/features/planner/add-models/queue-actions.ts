import { Component, computed, inject, input, linkedSignal, output, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { firstValueFrom, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import type { QueueCreate, QueueItem, QueuePatch } from '../../../core/api/quick-contracts';
import { createResource } from '../../../core/data/resource';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import { Button } from '../../../shared/ui/button/button';
import { SubmitFeedback, SubmitFeedbackDirective, SubmitSummary } from '../../../shared/ui/forms';
import { plannerLinks } from '../data/planner-links';
import { ProjectChanges } from '../data/project-changes';

type Undo = components['schemas']['UndoView'];
type Operation = QueuePatch['operation'] | 'add' | 'another_set' | 'front' | 'undo';
type Result = QueueItem | Undo;
type Target = { item: QueueItem | undefined; scope: string };

@Component({
  selector: 'app-queue-actions',
  imports: [Button, RouterLink, SubmitFeedbackDirective, SubmitSummary],
  templateUrl: './queue-actions.html',
  host: { class: 'block min-w-0' },
})
export class QueueActions {
  private readonly api = inject(ApiClient);
  private readonly pending = inject(PendingSaves);
  private readonly changes = inject(ProjectChanges);

  readonly request = input<QueueCreate>();
  readonly entry = input<QueueItem>();
  readonly placement = input<'model' | 'picker' | 'edit' | 'project' | 'batch'>('picker');
  readonly plates = input<number | null>(null);
  readonly multipart = input(false);
  readonly name = input('');
  readonly changed = output<QueueItem | undefined>();
  readonly details = output<void>();

  protected readonly edit = plannerLinks.whatToPrint;
  protected readonly planning = signal(false);
  protected readonly message = signal('');
  private readonly scope = computed(() => {
    const target = this.request();
    return JSON.stringify([
      target?.model_id,
      target?.part_id,
      target?.revision_id,
      target?.plate_id,
      target?.plate_ids,
    ]);
  });
  protected readonly result = linkedSignal<Target, QueueItem | undefined>({
    source: () => ({ item: this.entry(), scope: this.scope() }),
    computation: (next, previous): QueueItem | undefined => {
      const last = previous?.value;
      if (
        next.scope === previous?.source.scope &&
        last &&
        next.item?.item_id === last.item_id &&
        next.item.version === last.version
      ) {
        return { ...next.item, event_id: last.event_id, undo: last.undo };
      }
      return next.item;
    },
  });
  protected readonly more = signal(false);
  private operation: Operation = 'add';
  private readonly unanswered = signal<TrackedSave<Result> | null>(null);

  readonly feedback = new SubmitFeedback({
    submit: () => this.send(),
    noAnswer: () => !!this.unanswered(),
    checkAgain: async () => {
      const save = this.unanswered();
      if (save) {
        await this.pending.lookUp(save);
      }
    },
    review: () => void this.review(),
  });

  protected readonly isSaving = this.feedback.busy;
  protected readonly extraSets = computed(() =>
    this.feedback.errors().some((issue) => issue.code === 'queue_sets')
      ? this.request()?.sets
      : null,
  );

  // Failure to read a count, forecast or optional pieces never blocks saving the intention.
  private readonly preview = createResource({
    params: () => (this.planning() ? this.name() : undefined),
    load: (q) => this.api.get('/api/v1/planner/add/models', { query: { q, limit: 24 } }),
  });

  protected readonly addText = computed(() => {
    const model = this.preview
      .data()
      ?.items.find((one) => one.model_id === this.request()?.model_id);
    if (model?.is_in_plan) {
      return 'Add to queue';
    }
    const count = this.plates() ?? model?.plates;

    return count ? `Add ${count} ${count === 1 ? 'plate' : 'plates'}` : 'Add to queue';
  });

  private readonly forecast = createResource({
    params: () => {
      const item = this.result();
      return this.placement() !== 'batch' &&
        this.placement() !== 'edit' &&
        this.placement() !== 'project' &&
        this.message() &&
        item &&
        (item.state === 'queued' || item.state === 'waiting') &&
        item.run_ids.length
        ? [item.item_id, item.version]
        : undefined;
    },
    load: () => this.api.get('/api/v1/planner/queue/forecast'),
  });

  protected readonly counts = computed(() => {
    const item = this.result();
    if (!item || !['queued', 'waiting'].includes(item.state) || !item.run_ids.length) {
      return '';
    }

    const count = item.run_ids.length;
    const ids = new Set(item.run_ids);
    const rows = this.forecast
      .data()
      ?.rows.filter((row) => row.item_id === item.item_id && row.run_id && ids.has(row.run_id));
    const facts = [count === 1 ? '1 plate' : `${count} plates`];
    if (rows?.length === count && new Set(rows.map((row) => row.run_id)).size === count) {
      const ready = rows.filter((row) => row.state === 'ready').length;
      facts.push(`${ready} ready`);
      const reasons = new Map<string, number>();
      for (const row of rows) {
        if (row.state === 'ready' || !row.run_id) {
          continue;
        }
        const why = row.reasons[0] ?? row.state;
        reasons.set(why, (reasons.get(why) ?? 0) + 1);
      }
      for (const [why, number] of reasons) {
        facts.push(waitingWords(number, why));
      }
    }
    return facts.join(' · ');
  });

  private readonly previous = createResource({
    params: () =>
      this.more() && this.multipart() && this.result()?.project_id
        ? this.request()?.model_id
        : undefined,
    load: (model_id) =>
      this.api.get('/api/v1/planner/models/{model_id}/printed-before', { path: { model_id } }),
  });

  private readonly earlier = computed(
    () => this.previous.data()?.questions.filter((one) => one.is_in_use) ?? [],
  );

  protected readonly offered = computed(() =>
    this.earlier().reduce((sum, one) => sum + one.pieces, 0),
  );

  run(operation: Operation): Promise<void> {
    if (!this.feedback.busy() && !this.feedback.waiting()) {
      this.operation = operation;
    }
    return this.feedback.submit();
  }

  private async review(): Promise<void> {
    try {
      const entries = await firstValueFrom(this.api.get('/api/v1/planner/queue'));
      const id = this.result()?.item_id;
      this.result.set(entries.find((one) => one.item_id === id));
      this.message.set('Queue refreshed. Check the latest changes.');
      this.previous.reload();
      this.changes.changed();
    } catch (error) {
      this.feedback.refuse(ApiProblem.from(error));
    }
  }

  private stale(): ApiProblem {
    return new ApiProblem({
      kind: 'problem',
      status: 409,
      code: 'queue_changed',
      detail: 'The queue changed. Check this item again.',
    });
  }

  private async send(): Promise<void> {
    const operation = this.operation;
    const item = this.result();
    const request = this.request();
    let save: TrackedSave<Result>;

    if (operation === 'undo' && item?.undo) {
      save = this.pending.startQuick<{ event_id: string }, Result>(
        { event_id: item.undo.id },
        (path, idempotencyKey) =>
          this.api.post('/api/v1/planner/undo/{event_id}', { path, idempotencyKey }),
        (stored) => of(stored as unknown as Undo),
      );
    } else if (operation === 'front' || operation === 'add' || operation === 'another_set') {
      if (!request) {
        throw this.stale();
      }

      save = this.pending.startQuick<components['schemas']['QueueCreate'], Result>(
        {
          ...request,
          sets: operation === 'another_set' && item ? 1 : (request.sets ?? 1),
          mode: operation === 'another_set' ? 'another_set' : 'reuse',
          priority: operation === 'front' ? 'next' : 'normal',
        },
        (body, idempotencyKey) => this.api.post('/api/v1/planner/queue', { body, idempotencyKey }),
        (stored) => of(stored as unknown as QueueItem),
      );
    } else if (item && operation !== 'undo') {
      const path = { item_id: item.item_id };
      const patch: QueuePatch = { operation, version: item.version };
      if (operation === 'reuse_pieces') {
        patch.basis = this.earlier()
          .map((one) => `${one.revision_id}:${one.pieces}`)
          .sort()
          .join(',');
      }
      save = this.pending.startQuick<QueuePatch, Result>(
        patch,
        (body, idempotencyKey) =>
          this.api.patch('/api/v1/planner/queue/{item_id}', { path, body, idempotencyKey }),
        (stored) => of(stored as unknown as QueueItem),
      );
    } else {
      throw this.stale();
    }

    const end = await save.send();
    if (end) {
      this.settle(end);
    } else {
      this.unanswered.set(save);
      void save.ended.then((late) => {
        this.unanswered.set(null);
        this.settle(late);
        this.feedback.present(false);
      });
    }
  }

  private settle(end: SaveEnd<Result>): void {
    if (end.kind === 'refused' || end.kind === 'closed') {
      this.feedback.refuse(end.problem);
      return;
    }

    const saved = end.kind === 'done' ? end.saved : null;
    this.more.set(false);
    this.planning.set(false);
    if (saved && 'item_id' in saved) {
      this.result.set(saved);
      const labels: Record<string, string> = {
        removed: 'Removed from queue',
        skipped: 'Skipped for now',
        complete: 'Build complete',
      };
      const promoted = this.operation === 'front' || this.operation === 'next';
      this.message.set(labels[saved.state] ?? (promoted ? 'Moved to the front' : 'In your queue'));
    } else {
      const entry = this.entry();
      this.result.set(entry ? { ...entry, undo: null, event_id: null } : undefined);
      this.message.set(saved?.detail ?? 'Queue changed. Check the queue.');
    }
    this.changes.changed();
    this.changed.emit(saved && 'item_id' in saved ? saved : undefined);
  }
}

export function waitingWords(count: number, reason: string): string {
  if (/^(complete|running|stopped|waiting|paused)$/i.test(reason)) return count + ' ' + reason;
  const plural = count > 1;
  if (/needs? (a new slice|slicing)/i.test(reason))
    return plural ? count + ' need slicing' : '1 · ' + reason;
  if (/fit check|waits? for fit/i.test(reason))
    return count + (plural ? ' wait' : ' waits') + ' for fit';
  if (/not enough|needs? filament/i.test(reason))
    return count + (plural ? ' need' : ' needs') + ' filament';
  return count + ' · ' + reason;
}
