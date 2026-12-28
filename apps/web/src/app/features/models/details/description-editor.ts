import { Component, computed, inject } from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import {
  ConflictChoice,
  ConflictValues,
  EditFormDirective,
  SaveProblem,
  TextAreaField,
  createEditForm,
  lengthRule,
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
import type { ModelHead } from '../data/model-types';
import { EditValues, editBody, editValues } from '../edit/edit-values';

interface DescriptionData {
  store: ModelStore;
  model: ModelHead;
  initial: string;
}

interface DescriptionValues {
  description: string;
  rest: EditValues;
}

function recordOf(model: ModelHead) {
  const rest = editValues(model);

  return {
    values: { description: rest.description, rest },
    version: model.version,
    changedAt: null,
  };
}

@Component({
  selector: 'app-description-editor',
  imports: [
    Button,
    ConflictChoice,
    ConflictValues,
    EditFormDirective,
    FormField,
    SaveProblem,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextAreaField,
  ],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <form class="col g8" #editor="appEditForm" [appEditForm]="form" [saveUnavailable]="offline()">
        <app-text-area-field
          label="Description"
          optional
          [most]="500"
          [formField]="form.fields.description"
        />
        @if (form.question()) {
          <app-conflict-values [form]="form" />
        } @else {
          <app-save-problem [form]="form" what="The description" />
        }
      </form>

      <button surfaceOther appButton (click)="surface.requestClose()">
        {{ form.noAnswer() ? 'Close' : 'Cancel' }}
      </button>

      @if (form.question()) {
        <app-conflict-choice surfaceMain [form]="form" what="The description" />
      } @else {
        <button
          surfaceMain
          appButton
          kind="primary"
          [saving]="form.saving()"
          [unavailable]="offline()"
          (click)="editor.save()"
        >
          Save description
        </button>
      }
    </app-surface-frame>
  `,
})
class DescriptionEditor {
  protected readonly surface = injectSurface<DescriptionData>();
  protected readonly offline = inject(Connection).isOffline;
  private readonly data = this.surface.data;
  private readonly api = inject(ApiClient);
  private readonly saves = inject(ModelSaves);
  private readonly surfaces = inject(Surfaces);

  protected readonly form = createEditForm<DescriptionValues, Done>({
    id: `description-${this.data.model.id}`,
    item: { noun: 'model', id: this.data.model.id },
    record: recordOf(this.data.model),
    fields: {
      description: { label: 'Description', noun: 'the description' },
      rest: { label: 'Rest', noun: 'the rest', same: () => true, show: () => '' },
    },
    rules: (path) => lengthRule(path.description, 500),
    send: ({ values, idempotencyKey }) =>
      this.api.put('/api/v1/library/models/{model_id}/details', {
        path: { model_id: this.data.model.id },
        body: editBody({ ...values.rest, description: values.description }),
        idempotencyKey,
      }),
    readStored: (result) => of(result as unknown as Done),
    readCurrent: () =>
      this.api
        .get('/api/v1/catalogue/models/{model_id}/page', { path: { model_id: this.data.model.id } })
        .pipe(map((page) => recordOf(page.model))),
    whenClosed: {
      name: () => 'the description',
      about: 'Description',
      reopen: () => openDescriptionEditor(this.surfaces, this.data),
      saved: (done) => this.saved(done),
    },
    onSaved: (done) => {
      this.surface.close();
      this.saved(done);
    },
    onKeptOther: () => {
      this.surface.close();
      this.saves.keptOther(() => this.data.store.reload());
    },
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer()
      ? 'Your changes to the description aren’t saved.'
      : null,
  );

  constructor() {
    if (!this.form.changed()) {
      this.form.fields.description().value.set(this.data.initial);
    }
  }

  private saved(done: Done): void {
    this.saves.saved(done, 'Description saved', () => this.data.store.reload());
  }
}

export function openDescriptionEditor(
  surfaces: Surfaces,
  data: DescriptionData,
  origin?: HTMLElement,
): void {
  surfaces.open<DescriptionEditor, DescriptionData>(DescriptionEditor, {
    kind: 'dialog',
    title: 'Description',
    data,
    origin,
  });
}
