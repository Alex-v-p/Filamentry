/**
 * The question before a model is deleted for good (board G70). It has no Undo, so it says what
 * goes and what stays, and a delete without an answer is looked up by its key.
 */
import { Component, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../core/api/api-client';
import { PendingSaves } from '../../core/saves/pending-saves';
import { SaveEnd, TrackedSave } from '../../core/saves/tracked-save';
import { Button } from '../../shared/ui/button/button';
import { Icon } from '../../shared/ui/icon/icon';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceProblem,
  injectSurface,
} from '../../shared/ui/surface';
import { Toasts } from '../../shared/ui/toast';
import { DeletionPreview, deletedLines, keptLines } from './deletion-words';

export interface DeleteForGoodData {
  preview: DeletionPreview;

  /** It is gone: the lists read again. */
  deleted: () => void;

  reopen: () => void;
}

@Component({
  selector: 'app-delete-for-good',
  imports: [Button, Icon, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [problem]="problem()">
      @if (surface.saving()) {
        <p class="m" role="status">Deleting the model and its files.</p>
      } @else {
        <p>This can’t be undone.</p>

        <div class="grid gap-6 min-[600px]:grid-cols-2">
          <div class="col g8">
            <h3 class="t3">Deleted</h3>

            <ul class="col g6 s">
              @for (line of deleted; track line) {
                <li class="flex gap-2">
                  <app-icon class="mt-0.5 flex-none" name="x" [size]="16" />

                  <span class="[overflow-wrap:anywhere]">{{ line }}</span>
                </li>
              }
            </ul>
          </div>

          <div class="col g8">
            <h3 class="t3">Stays</h3>

            <ul class="col g6 s">
              @for (line of kept; track line) {
                <li class="flex gap-2">
                  <app-icon class="mt-0.5 flex-none" name="check" [size]="16" />

                  <span class="[overflow-wrap:anywhere]">{{ line }}</span>
                </li>
              }
            </ul>
          </div>
        </div>

        @if (data.preview.is_in_watched_folder) {
          <p class="s m">
            The file is still in your folder, so it will be offered again at the next check.
          </p>
        }
      }

      <button
        appButton
        surfaceOther
        data-surface-focus
        [unavailable]="surface.saving()"
        (click)="surface.requestClose()"
      >
        {{ unanswered() ? 'Close' : 'Keep it in the archive' }}
      </button>

      <!-- One element for both, because the frame takes only one main button. -->
      <span surfaceMain class="contents">
        @if (unanswered()) {
          <button appButton kind="primary" [saving]="checking()" (click)="checkAgain()">
            Check again
          </button>
        } @else {
          <button
            appButton
            kind="danger"
            busyText="Deleting"
            [saving]="surface.saving()"
            (click)="delete()"
          >
            {{ refusal() ? 'Try again' : 'Delete for good' }}
          </button>
        }
      </span>
    </app-surface-frame>
  `,
})
export class DeleteForGood {
  protected readonly surface = injectSurface<DeleteForGoodData>();

  private readonly api = inject(ApiClient);

  private readonly pending = inject(PendingSaves);

  private readonly toasts = inject(Toasts);

  protected readonly data = this.surface.data;

  protected readonly deleted = deletedLines(this.data.preview);

  protected readonly kept = keptLines(this.data.preview);

  /** The delete that got no answer: nobody knows whether it worked. */
  protected readonly unanswered = signal<TrackedSave<unknown> | null>(null);

  protected readonly checking = signal(false);

  protected readonly refusal = signal<string | null>(null);

  protected readonly problem = computed<SurfaceProblem | null>(() => {
    if (this.surface.saving()) {
      return null;
    }

    if (this.unanswered()) {
      return {
        title: 'No answer. It may have worked.',
        text: 'The files may be gone. Filamentry looks it up as soon as the server answers.',
        tone: 'no-answer',
      };
    }

    const why = this.refusal();

    return why ? { title: 'It wasn’t deleted', text: `${why} Everything is as it was.` } : null;
  });

  protected async delete(): Promise<void> {
    if (this.surface.saving()) {
      return;
    }

    const modelId = this.data.preview.model_id;
    const save = this.pending.start<unknown>({
      send: (idempotencyKey) =>
        this.api.delete('/api/v1/catalogue/models/{model_id}', {
          path: { model_id: modelId },
          idempotencyKey,
        }),
    });

    void save.ended.then((end) => this.settle(end));

    this.refusal.set(null);
    this.surface.setSaving(true);

    const end = await save.send();

    this.surface.setSaving(false);

    if (!end) {
      this.unanswered.set(save);
    }
  }

  protected async checkAgain(): Promise<void> {
    const save = this.unanswered();

    if (save && !this.checking()) {
      this.checking.set(true);
      await this.pending.lookUp(save);
      this.checking.set(false);
    }
  }

  /** The result is known, at once or by a look-up. */
  private settle(end: SaveEnd<unknown>): void {
    const isOpen = this.surface.isOpen();

    this.unanswered.set(null);

    if (end.kind === 'done' || end.kind === 'removed') {
      this.surface.close();
      this.data.deleted();
      return;
    }

    if (isOpen) {
      this.refusal.set(end.problem.detail);
      return;
    }

    this.toasts.error(`${this.data.preview.model_name} is still there. ${end.problem.detail}`, {
      action: { label: 'Open again', run: this.data.reopen },
    });
  }
}
