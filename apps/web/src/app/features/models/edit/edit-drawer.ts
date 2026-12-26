/** "Edit" (M6, M9): one save for the whole form, one Undo, one question about differences. */
import { Component, computed, effect, inject, untracked, viewChild } from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { map, of, tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import {
  ConflictChoice,
  ConflictValues,
  EditFormDirective,
  MistakeSummary,
  SaveProblem,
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
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Done, ModelSaves } from '../data/model-saves';
import type { ModelStore } from '../data/model-store';
import { webAddressRule } from '../sources/link-rules';
import { EditValues, editBody, editValues, hasSeveralLinks, sameNames } from './edit-values';
import { NameList } from './name-list';

interface Data {
  store: ModelStore;
}

const MOST_DESCRIPTION_CHARACTERS = 500;

const MOST_SHORT_CHARACTERS = 120;

const EMPTY: EditValues = {
  name: '',
  description: '',
  otherNames: [],
  collections: [],
  tags: [],
  creator: '',
  link: '',
  licence: '',
  notes: '',
};

const listField = (label: string, noun: string) => ({
  label,
  noun,
  plural: true,
  show: (names: readonly string[]) => names.join(', ') || 'None',
  same: sameNames,
});

@Component({
  selector: 'app-edit-model',
  imports: [
    Button,
    ConflictChoice,
    ConflictValues,
    EditFormDirective,
    FormField,
    MistakeSummary,
    NameList,
    SaveProblem,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextAreaField,
    TextField,
  ],
  templateUrl: './edit-drawer.html',
})
class EditModel {
  protected readonly surface = injectSurface<Data>();

  private readonly store = this.surface.data.store;

  private readonly modelId = this.store.modelId()!;

  private readonly api = inject(ApiClient);

  private readonly saves = inject(ModelSaves);

  private readonly surfaces = inject(Surfaces);

  protected readonly editor = viewChild<EditFormDirective>('editor');

  /** The fingerprint of the values the form holds; the server refuses a save from older ones. */
  private basis = '';

  private severalLinks = false;

  protected readonly data = computed(() => this.store.data());

  protected readonly hasSeveralLinks = computed(() => {
    const data = this.data();

    return data ? hasSeveralLinks(data.model) : false;
  });

  private readonly tagList = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/library/tags'),
  });

  protected readonly knownTags = computed(
    () => this.tagList.data()?.tags.map((tag) => tag.name) ?? [],
  );

  protected readonly form = createEditForm<EditValues, Done>({
    id: `edit-model-${this.surface.data.store.modelId()}`,
    item: { noun: 'model', id: this.surface.data.store.modelId()! },
    record: { values: EMPTY, version: 0 },
    fields: {
      name: { label: 'Name', noun: 'the name' },
      description: { label: 'Description', noun: 'the description' },
      otherNames: listField('Also called', 'the other names'),
      collections: listField('Collections', 'the collections'),
      tags: listField('Tags', 'the tags'),
      creator: { label: 'Made by', noun: 'the maker' },
      link: { label: 'Source link', noun: 'the link' },
      licence: { label: 'Licence', noun: 'the licence' },
      notes: { label: 'Notes', noun: 'the notes' },
    },
    rules: (path) => {
      nameRule(path.name, 'Give the model a name.');
      lengthRule(path.description, MOST_DESCRIPTION_CHARACTERS);
      lengthRule(path.creator, MOST_SHORT_CHARACTERS);
      lengthRule(path.licence, MOST_SHORT_CHARACTERS);
      lengthRule(path.notes);
      webAddressRule(path.link, false);
    },
    send: (request) =>
      this.api.put('/api/v1/library/models/{model_id}/details', {
        path: { model_id: this.modelId },
        body: editBody(request.values, this.basis, this.severalLinks),
        idempotencyKey: request.idempotencyKey,
      }),
    readStored: (result) => of(result as unknown as Done),
    readCurrent: () =>
      this.api
        .get('/api/v1/catalogue/models/{model_id}/page', { path: { model_id: this.modelId } })
        .pipe(
          tap((page) => this.remember(page.model)),
          map((page) => ({
            values: editValues(page.model),
            version: page.model.version,
            changedAt: null,
          })),
        ),
    whenClosed: {
      name: (values) => values.name,
      about: 'Model',
      reopen: () => void openEditModel(this.surfaces, this.surface.data),
      saved: (done) => this.finish(done),
    },
    onSaved: (done) => {
      this.surface.close();
      this.finish(done);
    },
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? 'You haven’t saved your changes.' : null,
  );

  constructor() {
    let isFilled = false;

    // Filled once: a refresh of the page never touches an open form.
    effect(() => {
      const data = this.data();

      if (data && !isFilled) {
        isFilled = true;
        untracked(() => {
          this.remember(data.model);
          this.form.load({ values: editValues(data.model), version: data.model.version });
        });
      }
    });
  }

  private remember(model: { basis: string; links: unknown[] }): void {
    this.basis = model.basis;
    this.severalLinks = model.links.length > 1;
  }

  private finish(done: Done): void {
    this.saves.saved(done, 'Changes saved', () => this.store.reload());
  }
}

export function openEditModel(surfaces: Surfaces, data: Data): SurfaceRef<void> {
  return surfaces.open<EditModel, Data>(EditModel, { kind: 'drawer', title: 'Edit', data });
}
