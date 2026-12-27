/** "Rename" and "Move to another revision" of a file (M28.10, M28.1). */
import { Component, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { randomId } from '../../../core/api/random-id';
import { ApiProblem } from '../../../core/api/problem';
import { Button } from '../../../shared/ui/button/button';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceProblem,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { FileRow, ModelContentChanges } from './file-actions';

export interface RevisionChoice {
  id: string;

  label: string;
}

interface Data {
  modelId: string;

  file: FileRow;

  /** Empty for "Rename". */
  revisions: readonly RevisionChoice[];
}

@Component({
  selector: 'app-file-dialog',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [unsaved]="unsaved()" [problem]="problem()">
      <form class="col g16" (submit)="$event.preventDefault(); save()">
        @if (isMove) {
          <fieldset class="col g8">
            <legend class="lab">Which revision does it belong to?</legend>

            @for (revision of others; track revision.id) {
              <label class="radio">
                <input
                  type="radio"
                  name="revision"
                  [checked]="chosen() === revision.id"
                  (change)="chosen.set(revision.id)"
                />

                <span>Revision {{ revision.label }}</span>
              </label>
            }
          </fieldset>
        } @else {
          <label class="field">
            <span class="lab">File name</span>

            <input
              class="input"
              type="text"
              maxlength="200"
              [value]="name()"
              (input)="name.set($any($event.target).value)"
            />
          </label>
        }
      </form>

      <button surfaceOther appButton (click)="surface.requestClose()">Cancel</button>

      <button
        surfaceMain
        appButton
        kind="primary"
        busyText="Saving"
        [saving]="isSaving()"
        [unavailable]="!canSave()"
        (click)="save()"
      >
        {{ isMove ? 'Move' : 'Rename' }}
      </button>
    </app-surface-frame>
  `,
})
class FileDialog {
  protected readonly surface = injectSurface<Data>();

  private readonly api = inject(ApiClient);

  private readonly toasts = inject(Toasts);

  private readonly changes = inject(ModelContentChanges);

  private readonly file = this.surface.data.file;

  protected readonly isMove = this.surface.data.revisions.length > 0;

  protected readonly others = this.surface.data.revisions.filter(
    (revision) => revision.id !== this.surface.data.file.revision_id,
  );

  protected readonly name = signal(this.surface.data.file.name);

  protected readonly chosen = signal('');

  protected readonly isSaving = signal(false);

  protected readonly problem = signal<SurfaceProblem | null>(null);

  protected readonly canSave = computed(() =>
    this.isMove
      ? this.chosen() !== ''
      : this.name().trim() !== '' && this.name().trim() !== this.file.name,
  );

  protected readonly unsaved = computed(() =>
    !this.isMove && this.name() !== this.file.name ? 'The new name isn’t saved.' : null,
  );

  protected save(): void {
    if (!this.canSave() || this.isSaving()) {
      return;
    }

    const path = { model_id: this.surface.data.modelId, model_file_id: this.file.id };
    const request = this.isMove
      ? this.api.put('/api/v1/imports/models/{model_id}/files/{model_file_id}/revision', {
          path,
          body: { revision_id: this.chosen() },
          idempotencyKey: randomId(),
        })
      : this.api.put('/api/v1/imports/models/{model_id}/files/{model_file_id}/name', {
          path,
          body: { name: this.name().trim() },
          idempotencyKey: randomId(),
        });

    this.isSaving.set(true);
    this.surface.setSaving(true);
    request.subscribe({
      next: () => {
        this.surface.setSaving(false);
        this.surface.close();
        this.toasts.success(this.isMove ? 'File moved' : 'File renamed');
        this.changes.note();
      },
      error: (error: unknown) => {
        const problem = ApiProblem.from(error);

        this.isSaving.set(false);
        this.surface.setSaving(false);
        this.problem.set(
          problem.isConnectionProblem
            ? { title: 'No answer. Try again.', tone: 'no-answer' }
            : { title: 'This didn’t work.', text: problem.detail },
        );
      },
    });
  }
}

export function openFileDialog(surfaces: Surfaces, data: Data, origin: HTMLElement): void {
  surfaces.open<FileDialog, Data>(FileDialog, {
    kind: 'dialog',
    title: data.revisions.length > 0 ? 'Move to another revision' : 'Rename the file',
    origin,
    data,
  });
}
