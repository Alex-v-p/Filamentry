/** "Edit" (M6, M9): one save for the whole form, one Undo, one question about differences. */
import { Component, computed, effect, inject, signal, untracked, viewChild } from '@angular/core';
import { FormField, SchemaPath, applyWhen } from '@angular/forms/signals';
import { map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import {
  ChangedElsewhereNote,
  ConflictChoice,
  ConflictValues,
  CurrentRecord,
  EditFormDirective,
  RecordGone,
  SubmitFieldDirective,
  SubmitSummary,
  TextAreaField,
  TextField,
  createEditForm,
  lengthRule,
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
import type { ModelHead } from '../data/model-types';
import { webAddressRule } from '../sources/link-rules';
import {
  EMPTY_EDIT,
  EditValues,
  editBody,
  editValues,
  leavesLinksAlone,
  sameNames,
} from './edit-values';
import { LicenceField } from './licence-field';
import { NameList } from './name-list';

interface Data {
  store: ModelStore;
}

const MOST_DESCRIPTION_CHARACTERS = 500;

const MOST_SHORT_CHARACTERS = 120;

/** Kept with the values it belongs to. It is never a change of the owner, and never in question. */
const hiddenField = (label: string) => ({ label, noun: label, same: () => true });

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
    ChangedElsewhereNote,
    ConflictChoice,
    ConflictValues,
    EditFormDirective,
    FormField,
    LicenceField,
    NameList,
    RecordGone,
    SubmitFieldDirective,
    SubmitSummary,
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

  protected readonly leavesLinksAlone = leavesLinksAlone;

  /** Every version that was read while this form is open: none of its texts is refused here. */
  private readonly stored = signal<readonly EditValues[]>([]);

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
    record: { values: EMPTY_EDIT, version: 0 },
    fields: {
      name: {
        label: 'Name',
        noun: 'the name',
        // A blank name keeps the stored title, including while merging a newer edit.
        same: (typed, stored) => !typed.trim() || typed.trim() === stored.trim(),
      },
      description: { label: 'Description', noun: 'the description' },
      otherNames: listField('Also called', 'the other names'),
      collections: listField('Collections', 'the collections'),
      tags: listField('Tags', 'the tags'),
      creator: { label: 'Made by', noun: 'the maker' },
      link: { label: 'Source link', noun: 'the link' },
      licence: { label: 'Licence', noun: 'the licence' },
      notes: { label: 'Notes', noun: 'the notes' },
      basis: hiddenField('Basis'),
      severalLinks: hiddenField('Several links'),
    },
    rules: (path) => {
      lengthRule(path.name, MOST_SHORT_CHARACTERS);
      this.limit(path.description, 'description', MOST_DESCRIPTION_CHARACTERS);
      this.limit(path.creator, 'creator', MOST_SHORT_CHARACTERS);
      this.limit(path.licence, 'licence', MOST_SHORT_CHARACTERS);
      this.limit(path.notes, 'notes');
      webAddressRule(path.link, false);
    },
    send: (request) =>
      this.api.put('/api/v1/library/models/{model_id}/details', {
        path: { model_id: this.modelId },
        body: editBody({
          ...request.values,
          name:
            request.values.name.trim() ||
            (
              this.stored().find((record) => record.basis === request.values.basis) ??
              this.stored().at(-1)
            )?.name ||
            '',
        }),
        idempotencyKey: request.idempotencyKey,
      }),
    readStored: (result) => of(result as unknown as Done),
    readCurrent: () =>
      this.api
        .get('/api/v1/catalogue/models/{model_id}/page', { path: { model_id: this.modelId } })
        .pipe(map((page) => this.recordOf(page.model))),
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
    onKeptOther: () => {
      this.surface.close();
      this.saves.keptOther(() => this.store.reload());
    },
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? 'You haven’t saved your changes.' : null,
  );

  /** The page has no data any more, or the server said so; a save under way is waited for. */
  protected readonly isGone = computed(
    () =>
      this.form.gone() ||
      (this.store.isGone() && this.form.changed() && !this.form.saving() && !this.form.noAnswer()),
  );

  /** Once filled it stays, also when the page has nothing to show any more. */
  protected readonly isShown = computed(() => this.stored().length > 0 || this.isGone());

  constructor() {
    effect(() => {
      const model = this.store.data()?.model;
      const isGone = this.store.isGone();

      untracked(() => {
        if (model) {
          // Changed or restored fields stay as they are.
          this.form.refresh(this.recordOf(model));
        } else if (isGone && !this.form.changed()) {
          this.surface.close();
        }
      });
    });
  }

  protected closeWithoutSaving(): void {
    this.form.discard();
    this.surface.close();
  }

  private recordOf(model: ModelHead): CurrentRecord<EditValues> {
    const values = editValues(model);

    this.stored.update((all) => [...all.filter((one) => one.basis !== values.basis), values]);

    return { values, version: model.version, changedAt: null };
  }

  /** The server allows a longer text that is stored already, so only a new one is limited. */
  private limit(
    path: SchemaPath<string>,
    key: 'description' | 'creator' | 'licence' | 'notes',
    most?: number,
  ): void {
    applyWhen(
      path,
      ({ value }) => !this.stored().some((one) => one[key].trim() === value().trim()),
      (text) => lengthRule(text, most),
    );
  }

  private finish(done: Done): void {
    this.saves.saved(done, 'Changes saved', () => this.store.reload());
  }
}

export function openEditModel(surfaces: Surfaces, data: Data): SurfaceRef<void> {
  return surfaces.open<EditModel, Data>(EditModel, { kind: 'drawer', title: 'Edit', data });
}
