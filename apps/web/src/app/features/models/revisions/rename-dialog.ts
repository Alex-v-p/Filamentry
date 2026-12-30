/** "Change name and note" of a revision (M3.10). */
import { Component, computed, effect, inject, untracked } from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { Button } from '../../../shared/ui/button/button';
import {
  ChangedElsewhereNote,
  ConflictChoice,
  ConflictValues,
  EditFormDirective,
  RecordGone,
  SubmitFieldDirective,
  SubmitSummary,
  TextAreaField,
  TextField,
  createEditForm,
  lengthRule,
  nameRule,
} from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Done, ModelSaves } from '../data/model-saves';
import type { ModelStore } from '../data/model-store';
import { revisionIn } from '../data/revision-in';

interface Data {
  store: ModelStore;

  revisionId: string;
}

interface Values {
  label: string;

  note: string;
}

const MOST_NOTE_CHARACTERS = 500;

@Component({
  selector: 'app-rename-revision',
  imports: [
    Button,
    ChangedElsewhereNote,
    ConflictChoice,
    ConflictValues,
    EditFormDirective,
    FormField,
    RecordGone,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextAreaField,
    TextField,
  ],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <form class="col g16" #editor="appEditForm" [appEditForm]="form">
        <app-text-field appSubmitField="label" label="Name" [formField]="form.fields.label" />

        <app-text-area-field
          appSubmitField="note"
          label="What changed"
          optional
          [formField]="form.fields.note"
        />

        @if (form.question()) {
          <app-conflict-values [form]="form" />
        } @else {
          <app-changed-elsewhere-note class="empty:hidden" [form]="form" />
        }

        @if (form.gone()) {
          <app-record-gone
            title="This revision was deleted on another device"
            [typedText]="form.typedText()"
            (closed)="surface.close()"
          />
        }
      </form>

      @if (form.question()) {
        <app-conflict-choice surfaceMain [form]="form" [what]="what" />
      }

      @if (!form.question() && !form.gone()) {
        <app-submit-summary surfaceNote [feedback]="editor.submission" />
      }

      @if (!form.question() && !form.gone()) {
        <button surfaceOther appButton (click)="surface.requestClose()">
          {{ form.noAnswer() ? 'Close' : 'Cancel' }}
        </button>
      }

      @if (!form.question() && !form.gone()) {
        <button
          surfaceMain
          appButton
          kind="primary"
          busyText="Saving"
          [saving]="form.saving()"
          (click)="editor.save()"
        >
          Save
        </button>
      }
    </app-surface-frame>
  `,
})
class RenameRevision {
  protected readonly surface = injectSurface<Data>();

  private readonly store = this.surface.data.store;

  private readonly revisionId = this.surface.data.revisionId;

  private readonly api = inject(ApiClient);

  private readonly saves = inject(ModelSaves);

  private readonly surfaces = inject(Surfaces);

  private readonly revision = computed(() =>
    this.store.data()?.revisions.find((one) => one.id === this.revisionId),
  );

  protected readonly what = 'The name and note';

  protected readonly form = createEditForm<Values, Done>({
    id: `rename-revision-${this.surface.data.revisionId}`,
    item: { noun: 'model', id: this.surface.data.store.modelId()! },
    record: { values: { label: '', note: '' }, version: 0 },
    fields: {
      label: { label: 'Name', noun: 'the name' },
      note: { label: 'What changed', noun: 'the note' },
    },
    rules: (path) => {
      nameRule(path.label, 'Give the revision a name.');
      lengthRule(path.note, MOST_NOTE_CHARACTERS);
    },
    send: (request) =>
      this.api.patch('/api/v1/library/revisions/{revision_id}', {
        path: { revision_id: this.revisionId },
        body: {
          label: request.values.label.trim(),
          notes: request.values.note.trim() || null,
          version: request.version!,
          archived: false,
        },
        idempotencyKey: request.idempotencyKey,
      }),
    readStored: (result) => of(result as unknown as Done),
    readCurrent: () =>
      this.api
        .get('/api/v1/catalogue/models/{model_id}/page', {
          path: { model_id: this.store.modelId()! },
        })
        .pipe(
          map((page) => {
            const revision = revisionIn(page, this.revisionId);

            return {
              values: { label: revision.label, note: revision.note ?? '' },
              version: revision.version,
              changedAt: null,
            };
          }),
        ),
    explain: (problem) =>
      problem.code === 'label_taken' ? { label: { message: problem.detail } } : null,
    whenClosed: {
      name: () => `revision ${this.revision()?.label ?? ''}`,
      about: 'Revision',
      reopen: () =>
        openRename(this.surfaces, this.surface.data, document.activeElement as HTMLElement),
      saved: (done) => this.finish(done),
    },
    onSaved: (done) => {
      this.surface.close();
      this.finish(done);
    },
    onKeptOther: () => {
      this.surface.close();
      this.saves.keptOther(() => this.store.reload());
    },
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer()
      ? `The name and note of revision ${this.revision()?.label} aren’t saved.`
      : null,
  );

  constructor() {
    effect(() => {
      const revision = this.revision();

      if (revision) {
        // Changed fields stay as they are.
        untracked(() =>
          this.form.refresh({
            values: { label: revision.label, note: revision.note ?? '' },
            version: revision.version,
            changedAt: null,
          }),
        );
      }
    });
  }

  private finish(done: Done): void {
    this.saves.saved(done, 'Revision saved', () => this.store.reload());
  }
}

export function openRename(surfaces: Surfaces, data: Data, origin: HTMLElement): void {
  surfaces.open<RenameRevision, Data>(RenameRevision, {
    kind: 'dialog',
    title: 'Change name and note',
    data,
    origin,
  });
}
