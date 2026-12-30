import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { of } from 'rxjs';
import { formatDateTime } from '../../../core/format/instant';

import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { SaveActions } from '../../../core/saves/save-actions';
import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { Button } from '../../../shared/ui/button/button';
import { SubmitFeedbackDirective, SubmitSummary } from '../../../shared/ui/forms';
import { SubmitFeedback } from '../../../shared/ui/forms/form/submit-feedback';
import { SurfaceFrame, SurfaceOther, Surfaces, injectSurface } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { FilamentStore } from '../data/filament-store';
import { SpoolChanges } from '../forms/spool-changes';
import { UndoFilamentEntry } from '../weigh/undo-entry';
import { openLateSwapDialog } from './late-swap-dialog';
import type { ConfirmedPrint, LateSwapResult, ReviewAnswer, SlotReview } from './slot-types';
import { usedGrams } from './slot-words';

const REVIEWS = '/api/v1/filament/slot-reviews';
const ANSWER = '/api/v1/filament/slot-reviews/{review_id}/answer';

function useReviews(attemptId?: string) {
  const api = inject(ApiClient);
  const changes = inject(SpoolChanges);
  const store = inject(FilamentStore);

  const reviews = createResource({
    params: () => ({ revision: changes.revision(), printerId: store.slots()?.printer_id }),
    load: () => api.get(REVIEWS, { query: { attempt_id: attemptId } }),
  });
  keepFresh(reviews, { everyMs: null });
  return reviews;
}

@Component({
  selector: 'app-slot-review-link',
  imports: [Button],
  template: `
    @if (reviews.data()?.length || reviews.status() === 'failed') {
      <button appButton type="button" class="min-h-11" (click)="open($event)">Review swaps</button>
    }
  `,
})
export class SlotReviewLink {
  protected readonly reviews = useReviews();
  private readonly surfaces = inject(Surfaces);

  protected open(event: MouseEvent): void {
    openSlotReviews(this.surfaces, event.currentTarget as HTMLElement);
  }
}

type Answer = Exclude<ReviewAnswer['decision'], 'split'>;
type Selection = { review: SlotReview; decision: Answer } | { batch: SlotReview[] };

@Component({
  selector: 'app-slot-reviews',
  imports: [Button, SubmitFeedbackDirective, SubmitSummary, SurfaceFrame, SurfaceOther],
  template: `
    <app-surface-frame>
      <section [appSubmitFeedback]="feedback" class="col g12">
        @if (reviews.status() === 'failed') {
          <p role="alert">Couldn’t load the swaps.</p>
          <button appButton type="button" class="min-h-11 self-start" (click)="reviews.reload()">
            Try again
          </button>
        } @else if (!reviews.data()) {
          <p class="s m" role="status">Loading swaps</p>
        } @else {
          @for (review of visible(); track review.review_id) {
            <article class="panel col g8 p-3">
              <h3 class="b">{{ review.name ?? 'Print' }}</h3>
              <p class="s m">
                {{ time(review.started_at) ?? 'Time unknown' }} ·
                {{ review.channel == null ? 'Holder' : 'Channel ' + review.channel }}
              </p>
              @if (review.provenance === null) {
                <p>The print’s usage changed. Open the print to see what’s recorded now.</p>
              } @else {
                <p>
                  {{ amount(review) }} on {{ review.from_spool?.label ?? 'its original spool' }}.
                </p>
                @if (review.to_spool; as spool) {
                  <p>{{ spool.label }} may have been used.</p>
                }
              }
              <div class="flex flex-wrap gap-2">
                @if (review.to_spool && review.provenance !== null) {
                  <button
                    appButton
                    kind="primary"
                    type="button"
                    class="min-h-11 max-w-full whitespace-normal wrap-anywhere"
                    [saving]="isSaving()"
                    (click)="choose(review, 'move')"
                  >
                    {{ review.grams === null ? 'Move it to' : 'Move to' }}
                    {{ review.to_spool.label }}
                  </button>
                }
                <button
                  appButton
                  type="button"
                  class="min-h-11"
                  [disabled]="isSaving()"
                  (click)="choose(review, 'keep')"
                >
                  Keep
                </button>
                <button
                  appButton
                  type="button"
                  class="min-h-11"
                  [disabled]="isSaving()"
                  (click)="choose(review, 'later')"
                >
                  Later
                </button>
              </div>

              <div class="flex flex-wrap gap-2">
                <button
                  appButton
                  type="button"
                  class="min-h-11"
                  (click)="correct(review.attempt_id, $event)"
                >
                  Open print
                </button>
                @if (review.from_spool && review.to_spool && review.provenance !== null) {
                  <button
                    appButton
                    type="button"
                    class="min-h-11"
                    [disabled]="isBusy()"
                    (click)="details(review)"
                  >
                    More
                  </button>
                }
              </div>
            </article>
          } @empty {
            <p>No swaps to review.</p>
          }

          @if (batch(); as group) {
            <button
              appButton
              kind="primary"
              type="button"
              class="min-h-11 self-start"
              [saving]="isSaving()"
              (click)="chooseAll(group)"
            >
              Move all {{ group.length }}
            </button>
          }
        }
      </section>

      <div surfaceNote class="w-full"><app-submit-summary [feedback]="feedback" /></div>

      <button appButton surfaceOther type="button" (click)="surface.close()">Close</button>
    </app-surface-frame>
  `,
})
class SlotReviews {
  protected readonly surface = injectSurface<{ attemptId?: string; swap?: string }>();
  protected readonly time = formatDateTime;
  private readonly deferred = signal<string[]>([]);
  protected readonly visible = computed(() =>
    ((this.reviews.data() ?? []) as SlotReview[]).filter(
      (row) =>
        (!this.surface.data?.swap || row.slot_event_id === this.surface.data.swap) &&
        !this.deferred().includes(row.review_id),
    ),
  );
  protected readonly reviews = useReviews(this.surface.data?.attemptId);

  private readonly api = inject(ApiClient);
  private readonly pending = inject(PendingSaves);
  private readonly saves = inject(SaveActions);
  private readonly undo = inject(UndoFilamentEntry);
  private readonly changes = inject(SpoolChanges);
  private readonly printForms = inject(PrintResultForms);
  private readonly surfaces = inject(Surfaces);
  private readonly toasts = inject(Toasts);
  private readonly destroyed = inject(DestroyRef);
  private readonly selected = signal<Selection | null>(null);
  private readonly tracked = signal<TrackedSave<LateSwapResult> | null>(null);

  protected readonly isBusy = computed(() => this.feedback.busy() || !!this.tracked());

  protected readonly feedback = new SubmitFeedback({
    submit: () => this.send(),
    revision: this.selected,
    noAnswer: () => this.tracked()?.isWaiting() ?? false,
    checkAgain: async () => {
      const save = this.tracked();
      if (save) {
        await this.pending.lookUp(save);
      }
    },
    review: () => this.reviews.reload(),
  });

  protected readonly isSaving = this.feedback.busy;

  protected readonly batch = computed(() => {
    const rows = this.visible();
    const to = rows[0]?.to_spool_id;
    const oneLinePerPrint = new Set(rows.map((review) => review.attempt_id)).size === rows.length;

    return rows.length > 1 &&
      rows.length <= 100 &&
      oneLinePerPrint &&
      to &&
      rows.every(
        (review) =>
          !!review.slot_event_id &&
          review.slot_event_id === rows[0].slot_event_id &&
          review.to_spool_id === to &&
          review.grams !== null &&
          review.provenance,
      )
      ? rows
      : null;
  });

  protected amount(review: SlotReview): string {
    return usedGrams(review.grams, review.provenance) ?? 'Grams unknown';
  }

  protected choose(review: SlotReview, decision: Answer): void {
    this.submit({ review, decision });
  }

  protected chooseAll(batch: SlotReview[]): void {
    this.submit({ batch });
  }

  private submit(selection: Selection): void {
    if (!this.isBusy()) {
      this.selected.set(selection);
    }

    void this.feedback.submit();
  }

  protected correct(attemptId: string, event: MouseEvent): void {
    void this.printForms.open(
      { use: 'change', printId: attemptId, focus: 'grams' },
      event.currentTarget as HTMLElement,
    );
  }

  protected details(review: SlotReview): void {
    if (review.from_spool && review.to_spool) {
      const print: ConfirmedPrint = {
        ...review,
        from_spool: review.from_spool,
        started_at: review.started_at ?? null,
      };
      openLateSwapDialog(this.surfaces, {
        prints: [print],
        since: `${review.to_spool.label} may have been used.`,
        toSpool: review.to_spool,
        startsSeenAtMs: null,
      });
    }
  }

  private async send(): Promise<void> {
    const selection = this.selected();

    if (!selection) {
      return;
    }

    const readStored = (result: unknown) => of(result as LateSwapResult);
    let save: TrackedSave<LateSwapResult>;

    if ('batch' in selection) {
      const body = {
        to_spool_id: selection.batch[0].to_spool_id!,
        moves: selection.batch.map((review) => ({
          attempt_id: review.attempt_id,
          settlement_number: review.settlement_number,
          from_spool_id: review.from_spool_id!,
          channel: review.channel,
        })),
      };
      save = this.pending.startQuick(
        body,
        (snapshot, idempotencyKey) =>
          this.api.post('/api/v1/filament/slots/late-swap', {
            body: snapshot,
            idempotencyKey,
          }),
        readStored,
      );
    } else {
      const { review, decision } = selection;
      const body: ReviewAnswer = {
        attempt_id: review.attempt_id,
        settlement_number: review.settlement_number,
        decision,
        override_tokens: [],
      };
      save = this.pending.startQuick(
        body,
        (snapshot, idempotencyKey) =>
          this.api.post(ANSWER, {
            path: { review_id: review.review_id },
            body: snapshot,
            idempotencyKey,
          }),
        readStored,
      );
    }

    this.tracked.set(save);
    const end = await save.send();

    if (end) {
      this.finished(selection, end);
    } else {
      void save.ended.then((later) => this.finished(selection, later, true));
    }
  }

  private finished(selection: Selection, end: SaveEnd<LateSwapResult>, late = false): void {
    this.tracked.set(null);

    if (end.kind === 'refused' || end.kind === 'closed') {
      if (this.destroyed.destroyed) {
        this.toasts.error(end.problem.detail);
      } else {
        this.feedback.refuse(end.problem);
        if (late) {
          this.feedback.present(false);
        }
      }
      return;
    }

    if (end.kind !== 'done' || !end.saved) {
      this.changes.changed();
      return;
    }

    const result = end.saved;
    if ('decision' in selection && selection.decision === 'later') {
      this.deferred.update((list) => [...list, selection.review.review_id]);
      if (!this.visible().length) this.surface.close();
      return;
    }

    this.changes.changed();
    const [first, ...also] = result.event_ids;

    if ('decision' in selection && selection.decision === 'keep') {
      const eventId = result.undo?.kind === 'activity' ? result.undo.id : null;
      this.toasts.success('Kept on its spool', {
        action: eventId ? { label: 'Undo', run: () => this.undoKeep(eventId) } : undefined,
      });
      return;
    }

    const left = result.left_out.length;
    const moved = result.moved.length;
    if (!moved && left) {
      this.toasts.error('The prints or slots changed. Open the prints to check the grams.');
      return;
    }

    this.toasts.success(
      `Moved ${moved === 1 ? '1 print' : `${moved} prints`}${left ? ` · ${left} left to check` : ''}`,
      {
        action: first
          ? { label: 'Undo', run: () => this.undo.run('undoing the filament move', first, also) }
          : undefined,
      },
    );
  }

  private undoKeep(eventId: string): void {
    void this.saves.run({
      doing: 'undoing the swap answer',
      notDone: 'Couldn’t undo the answer.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/activity/{event_id}/undo', {
          path: { event_id: eventId },
          idempotencyKey,
        }),
      done: () => this.changes.changed(),
    });
  }
}

export function openSlotReviews(
  surfaces: Surfaces,
  origin?: HTMLElement,
  attemptId?: string,
  swap?: string,
): void {
  surfaces.open(SlotReviews, {
    kind: 'drawer',
    title: 'Review swaps',
    origin,
    data: { attemptId, swap },
  });
}
