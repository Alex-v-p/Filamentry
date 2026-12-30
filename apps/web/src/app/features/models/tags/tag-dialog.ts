/** "Change this tag here" (M10.6): another text on this model only. One save with one Undo. */
import { Component, computed, effect, inject, untracked } from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { Button } from '../../../shared/ui/button/button';
import {
  CurrentRecord,
  EditFormDirective,
  RecordGone,
  SubmitFieldDirective,
  SubmitSummary,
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
import type { ModelHead } from '../data/model-types';
import { EMPTY_EDIT, EditValues, addName, editBody, editValues } from '../edit/edit-values';

const MOST_TAG_CHARACTERS = 40;

interface Data {
  store: ModelStore;

  tag: string;
}

interface Values {
  tag: string;

  /** Not on screen: everything else that the same save sends along, as it is stored. */
  rest: EditValues;
}

/** The other tags keep their place; a tag that is there already isn't added twice. */
export function withChangedTag(rest: EditValues, before: string, after: string): EditValues {
  const tags = rest.tags
    .map((tag) => (tag === before ? after : tag))
    .reduce<readonly string[]>(addName, []);

  // Taken off on another device meanwhile: the new text is added all the same.
  return { ...rest, tags: addName(tags, after) };
}

@Component({
  selector: 'app-tag-dialog',
  imports: [
    Button,
    EditFormDirective,
    FormField,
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
        <app-text-field
          appSubmitField="tag"
          label="Tag"
          hint="Only on this model"
          [formField]="form.fields.tag"
        />

        @if (form.gone()) {
          <app-record-gone
            title="This model was deleted on another device"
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

      @if (!form.gone()) {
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
class TagDialog {
  protected readonly surface = injectSurface<Data>();

  private readonly store = this.surface.data.store;

  private readonly before = this.surface.data.tag;

  private readonly api = inject(ApiClient);

  private readonly saves = inject(ModelSaves);

  private readonly surfaces = inject(Surfaces);

  protected readonly form = createEditForm<Values, Done>({
    id: `tag-${this.surface.data.store.modelId()}-${this.surface.data.tag}`,
    item: { noun: 'model', id: this.surface.data.store.modelId()! },
    record: { values: { tag: this.surface.data.tag, rest: EMPTY_EDIT }, version: 0 },
    fields: {
      tag: { label: 'Tag', noun: 'the tag' },
      rest: { label: 'Rest', noun: 'the rest', same: () => true, show: () => '' },
    },
    rules: (path) => {
      nameRule(path.tag, 'Type a tag.');
      lengthRule(path.tag, MOST_TAG_CHARACTERS);
    },
    send: ({ values, idempotencyKey }) =>
      this.api.put('/api/v1/library/models/{model_id}/details', {
        path: { model_id: this.store.modelId()! },
        body: editBody(withChangedTag(values.rest, this.before, values.tag)),
        idempotencyKey,
      }),
    readStored: (result) => of(result as unknown as Done),
    // Anything else that was changed meanwhile goes along as it is now, so nothing is overwritten.
    readCurrent: () =>
      this.api
        .get('/api/v1/catalogue/models/{model_id}/page', {
          path: { model_id: this.store.modelId()! },
        })
        .pipe(map((page) => this.recordOf(page.model))),
    whenClosed: {
      name: () => `the tag “${this.before}”`,
      about: 'Tag',
      reopen: () =>
        openTagDialog(this.surfaces, this.surface.data, document.activeElement as HTMLElement),
      saved: (done) => this.finish(done),
    },
    onSaved: (done) => {
      this.surface.close();
      this.finish(done);
    },
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer()
      ? `The tag “${this.form.values().tag}” isn’t added.`
      : null,
  );

  constructor() {
    effect(() => {
      const model = this.store.data()?.model;

      if (model) {
        untracked(() => this.form.refresh(this.recordOf(model)));
      }
    });
  }

  private recordOf(model: ModelHead): CurrentRecord<Values> {
    return {
      values: { tag: this.before, rest: editValues(model) },
      version: model.version,
      changedAt: null,
    };
  }

  private finish(done: Done): void {
    this.saves.saved(done, 'Tag changed', () => this.store.reload());
  }
}

export function openTagDialog(surfaces: Surfaces, data: Data, origin: HTMLElement): void {
  surfaces.open<TagDialog, Data>(TagDialog, {
    kind: 'dialog',
    title: `Change “${data.tag}”`,
    data,
    origin,
  });
}
