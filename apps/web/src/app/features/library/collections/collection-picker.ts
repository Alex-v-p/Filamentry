/** Boards G48.5 and G51.8: the collections of one model, or one to add several models to. */
import { Component, computed, inject, signal, viewChild } from '@angular/core';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import { SaveProblem, createEditForm } from '../../../shared/ui/forms';
import { Icon } from '../../../shared/ui/icon/icon';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  createSurfaceStep,
  injectSurface,
} from '../../../shared/ui/surface';
import { BulkActions, BulkAnswer, BulkChange } from '../select/bulk-actions';
import { modelsText } from '../select/bulk-words';
import { SelectableModel, SelectedModels } from '../select/selected-models';
import { LibraryChanges } from '../tags/library-changes';
import { hashOf } from '../tags/text-hash';
import { MadeCollection, NewCollectionFields } from './new-collection-fields';

export interface CollectionPickerData {
  modelIds: string[];

  known: readonly SelectableModel[];

  reopen: () => void;
}

interface PickerValues {
  add: string[];

  remove: string[];
}

interface Choice {
  id: string;

  name: string;

  isChecked: boolean;

  /** All of several models are in it already. */
  isFixed: boolean;

  note: string;
}

@Component({
  selector: 'app-collection-picker',
  imports: [
    Button,
    Icon,
    NewCollectionFields,
    SaveProblem,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  templateUrl: './collection-picker.html',
})
export class CollectionPicker {
  private readonly api = inject(ApiClient);

  private readonly bulk = inject(BulkActions);

  private readonly changes = inject(LibraryChanges);

  private readonly selectedModels = inject(SelectedModels);

  protected readonly surface = injectSurface<CollectionPickerData>();

  private readonly modelIds = this.surface.data.modelIds;

  protected readonly isOne = this.modelIds.length === 1;

  private sent: BulkChange | null = null;

  protected readonly search = signal('');

  protected readonly newName = viewChild(NewCollectionFields);

  protected readonly step = createSurfaceStep({
    title: 'New collection',
    sentence: () => {
      const form = this.newName()?.form;
      const name = form?.values().name.trim();

      // Without an answer it may be made already, and leaving asks nothing.
      return name && !form?.noAnswer() ? `The new collection “${name}” isn’t made yet.` : null;
    },
    discard: () => this.newName()?.form.discard(),
  });

  protected readonly models = createResource<string[], SelectableModel[]>({
    params: () => this.modelIds,
    load: (ids) => this.selectedModels.load(ids, this.surface.data.known),
  });

  /** A to Z, as the server gives them. Read again after one was made. */
  protected readonly collections = createResource({
    params: () => this.changes.revision(),
    load: () => this.api.get('/api/v1/library/collections'),
    keepPrevious: true,
  });

  protected readonly form = createEditForm<PickerValues, BulkAnswer>({
    id: `library-collections-${hashOf(this.modelIds)}`,
    record: { values: { add: [], remove: [] }, version: null },
    fields: {
      add: { label: 'Added to', noun: 'the collections', plural: true },
      remove: { label: 'Taken out of', noun: 'the collections', plural: true },
    },
    send: (request) => {
      this.sent = this.change(request.values.add, request.values.remove);

      return this.sent.send(this.modelIds, request.idempotencyKey);
    },
    readStored: (result) => of(result as unknown as BulkAnswer),
    whenClosed: {
      name: () => 'the collections',
      about: 'Collections',
      reopen: this.surface.data.reopen,
      saved: (answer) => this.report(answer),
    },
    onSaved: (answer) => {
      this.surface.close();
      this.report(answer);
    },
  });

  protected readonly choices = computed<Choice[]>(() => {
    const models = this.models.data();

    // Without the models a tick would claim that they are in none.
    if (!models) {
      return [];
    }

    const { add, remove } = this.form.values();
    const words = this.search().trim().toLocaleLowerCase('nl');
    const found = (this.collections.data() ?? []).filter((collection) =>
      collection.name.toLocaleLowerCase('nl').includes(words),
    );

    return found.map(({ id, name }) => {
      const holding = models.filter((model) => model.collections.some((one) => one.id === id));
      const isFixed = !this.isOne && models.length > 0 && holding.length === models.length;
      const wasTicked = this.isOne && holding.length > 0;
      let note = '';

      if (isFixed) {
        note = `All ${models.length} are already in it`;
      } else if (!this.isOne && holding.length > 0) {
        const verb = holding.length === 1 ? 'is' : 'are';

        note = `${holding.length} of ${models.length} ${verb} already in it`;
      }

      return {
        id,
        name,
        isChecked: isFixed || add.includes(id) || (wasTicked && !remove.includes(id)),
        isFixed,
        note,
      };
    });
  });

  protected readonly buttonText = computed(() => {
    if (this.isOne) {
      return 'Save';
    }

    const count = this.form.values().add.length;

    if (count === 0) {
      return 'Add to collection';
    }

    return `Add to ${count === 1 ? '1 collection' : `${count} collections`}`;
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer()
      ? `You changed the collections of ${modelsText(this.modelIds.length)}.`
      : null,
  );

  protected toggle(choice: Choice): void {
    if (choice.isFixed || this.form.saving() || this.form.noAnswer()) {
      return;
    }

    const holds =
      this.isOne && !!this.models.data()?.[0]?.collections.some((one) => one.id === choice.id);
    const field = holds ? this.form.fields.remove() : this.form.fields.add();

    field.value.update((ids) =>
      ids.includes(choice.id) ? ids.filter((id) => id !== choice.id) : [...ids, choice.id],
    );
  }

  /** A collection made in the step comes back ticked; nothing is added to it yet. */
  protected made({ id }: MadeCollection): void {
    this.form.fields.add().value.update((ids) => [...ids, id]);
    this.search.set('');
    this.step.done();
  }

  protected save(): void {
    if (!this.form.changed()) {
      this.surface.close();
      return;
    }

    void this.form.save();
  }

  private change(add: string[], remove: string[]): BulkChange {
    const nameOf = (id: string) =>
      this.collections.data()?.find((collection) => collection.id === id)?.name ?? 'a collection';

    return {
      action: { kind: 'collections', added: add.map(nameOf), removed: remove.map(nameOf) },
      modelIds: this.modelIds,
      send: (modelIds, idempotencyKey) =>
        this.api.post('/api/v1/library/bulk/collections', {
          body: { model_ids: modelIds, add, remove },
          idempotencyKey,
        }),
    };
  }

  /** After a reload nothing was sent from here, and the restored values say what was. */
  private report(answer: BulkAnswer): void {
    const { add, remove } = this.form.values();

    this.bulk.report(this.sent ?? this.change(add, remove), answer);
  }
}
