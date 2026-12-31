/** "Rename" and "Move to another revision" of a file (M28.10, M28.1). */
import { Component, computed, inject } from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { Button } from '../../../shared/ui/button/button';
import {
  EditFormDirective,
  RadioField,
  RecordGone,
  SubmitFieldDirective,
  SubmitSummary,
  TextField,
  createEditForm,
  nameRule,
  requiredRule,
} from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { ModelSaves } from '../data/model-saves';
import { FileActions, FileRow, ModelContentChanges } from './file-actions';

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

interface Values {
  name: string;
  revision_id: string | null;
}

type FileAction = components['schemas']['FileActionOut'];

@Component({
  selector: 'app-file-dialog',
  imports: [
    Button,
    EditFormDirective,
    FormField,
    RadioField,
    RecordGone,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextField,
  ],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <form class="col g16" #editor="appEditForm" [appEditForm]="form">
        @if (isMove) {
          <app-radio-field
            appSubmitField="revision_id"
            label="Which revision does it belong to?"
            [choices]="destinations"
            [formField]="form.fields.revision_id"
          />
        } @else {
          <app-text-field appSubmitField="name" label="File name" [formField]="form.fields.name" />
        }

        @if (form.gone()) {
          <app-record-gone
            title="This file was removed"
            [typedText]="form.typedText()"
            (closed)="surface.close()"
          />
        }
      </form>

      @if (!form.gone()) {
        <app-submit-summary surfaceNote [feedback]="editor.submission" />
      }

      @if (!form.gone()) {
        <button surfaceOther appButton (click)="surface.requestClose()">
          {{ form.noAnswer() ? 'Close' : 'Cancel' }}
        </button>
      }

      @if (!form.gone() && !form.noAnswer()) {
        <button
          surfaceMain
          appButton
          kind="primary"
          class="min-h-11"
          [saving]="form.saving()"
          (click)="editor.save()"
        >
          {{ isMove ? 'Move' : 'Rename' }}
        </button>
      }
    </app-surface-frame>
  `,
})
class FileDialog {
  protected readonly surface = injectSurface<Data>();

  private readonly api = inject(ApiClient);

  private readonly saves = inject(ModelSaves);

  private readonly surfaces = inject(Surfaces);

  private readonly changes = inject(ModelContentChanges);

  private readonly actions = inject(FileActions);

  private readonly file = this.surface.data.file;

  protected readonly isMove = this.surface.data.revisions.length > 0;

  protected readonly destinations = this.surface.data.revisions
    .filter((revision) => revision.id !== this.file.revision_id)
    .map((revision) => ({ value: revision.id, text: `Revision ${revision.label}` }));

  protected readonly form = createEditForm<Values, FileAction>({
    id: `file-${this.file.id}-${this.isMove ? 'move' : 'rename'}`,
    item: { noun: 'model', id: this.surface.data.modelId },
    record: {
      values: { name: this.file.name, revision_id: null },
      version: this.isMove ? null : 0,
    },
    fields: {
      name: { label: 'File name', noun: 'the name', same: (a, b) => a.trim() === b.trim() },
      revision_id: { label: 'Revision', noun: 'the destination' },
    },
    rules: (path) => {
      if (this.isMove) {
        requiredRule(path.revision_id, 'Choose a revision to move the file to.');
      } else {
        nameRule(path.name, 'Enter a file name.');
      }
    },
    send: ({ values, idempotencyKey }) => this.send(values, idempotencyKey),
    readStored: (result) => of(result as unknown as FileAction),
    whenClosed: {
      name: () => this.file.name,
      about: this.isMove ? 'Move file' : 'Rename file',
      reopen: () =>
        openFileDialog(this.surfaces, this.surface.data, document.activeElement as HTMLElement),
      saved: (result) => this.finish(result),
    },
    onSaved: (result) => {
      this.surface.close();
      this.finish(result);
    },
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? 'The file change isn’t saved.' : null,
  );

  private send(values: Values, idempotencyKey: string) {
    const path = { model_id: this.surface.data.modelId, model_file_id: this.file.id };
    return this.isMove
      ? this.api.put('/api/v1/imports/models/{model_id}/files/{model_file_id}/revision', {
          path,
          body: { revision_id: values.revision_id! },
          idempotencyKey,
        })
      : this.api.put('/api/v1/imports/models/{model_id}/files/{model_file_id}/name', {
          path,
          body: { name: values.name.trim() },
          idempotencyKey,
        });
  }

  private finish(result: FileAction): void {
    if (this.isMove) {
      this.actions.savedFigureChange('File moved', result.event_id);
    } else {
      this.saves.saved(
        { id: result.model_file_id, event_id: result.event_id },
        'File renamed',
        () => this.changes.note(),
      );
    }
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
