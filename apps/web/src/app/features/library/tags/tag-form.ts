/** The tag dialog (boards G48.1 to G48.4): tags to add to and take off the selected models. */
import { Component, computed, inject } from '@angular/core';
import { FormField, validate } from '@angular/forms/signals';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import {
  EditFormDirective,
  SubmitFieldDirective,
  SubmitSummary,
  createEditForm,
} from '../../../shared/ui/forms';
import { Icon } from '../../../shared/ui/icon/icon';
import {
  MovesFocusOn,
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  injectSurface,
} from '../../../shared/ui/surface';
import { BulkActions, BulkAnswer, BulkChange } from '../select/bulk-actions';
import { SelectableModel, SelectedModels } from '../select/selected-models';
import { tagChangeSentence, tagsOn, tagsToAdd } from './tag-changes';
import { TagInput } from './tag-input';
import { TAG_TOO_LONG, isTooLong, sameTag } from './tag-suggestions';
import { hashOf } from './text-hash';

export interface TagFormData {
  modelIds: string[];

  known: readonly SelectableModel[];

  reopen: () => void;
}

interface TagValues {
  add: string[];

  remove: string[];

  /** The word that is still in the field. */
  word: string;
}

/** With more, the line of names ends in "and 7 more". */
const MOST_NAMES = 5;

@Component({
  selector: 'app-tag-form',
  imports: [
    Button,
    EditFormDirective,
    FormField,
    Icon,
    MovesFocusOn,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TagInput,
  ],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <form class="col g16" #editor="appEditForm" [appEditForm]="form">
        @if (names(); as text) {
          <p class="s m">{{ text }}</p>
        }

        <app-tag-input
          appSubmitField="word"
          label="Add tags"
          [formField]="form.fields.word"
          [tags]="tags.data()?.tags ?? []"
          [added]="form.values().add"
          (picked)="add($event)"
        />

        <div class="col g8">
          <p class="lab">{{ isSeveral ? 'On these models now' : 'On this model now' }}</p>

          @if (models.problem()) {
            <p class="s" role="alert">The tags didn’t load.</p>

            <button
              type="button"
              class="btn sm self-start"
              appMovesFocusOn
              (click)="models.reload()"
            >
              Try again
            </button>
          }

          <div class="row g8 wrap">
            @for (tag of chips(); track tag.name) {
              <!-- When it goes, the focus moves to the next one. -->
              <span class="tag" data-row>
                {{ tag.name }}

                @if (tag.note) {
                  <span class="m">{{ tag.note }}</span>
                }

                <button
                  type="button"
                  class="flex border-0 bg-transparent p-0.5"
                  appMovesFocusOn
                  [attr.aria-label]="'Remove ' + tag.name"
                  [attr.aria-disabled]="form.saving() || form.noAnswer() || null"
                  (click)="remove(tag.name)"
                >
                  <app-icon name="x" [size]="14" />
                </button>
              </span>
            }
          </div>

          @if (isSeveral) {
            <p class="s m">Removing one takes it off every selected model that has it.</p>
          }
        </div>
      </form>

      @if (editor.submission.errors().length && form.values().word.trim()) {
        <p surfaceNote class="s err-t">The typed tag isn’t saved. You can still change it.</p>
      }

      <app-submit-summary surfaceNote [feedback]="editor.submission" />

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        {{ form.noAnswer() ? 'Close' : 'Cancel' }}
      </button>

      <button
        surfaceMain
        appButton
        kind="primary"
        busyText="Saving"
        [saving]="form.saving()"
        (click)="save(editor)"
      >
        Save tags
      </button>
    </app-surface-frame>
  `,
})
export class TagForm {
  private readonly api = inject(ApiClient);

  private readonly bulk = inject(BulkActions);

  private readonly selectedModels = inject(SelectedModels);

  protected readonly surface = injectSurface<TagFormData>();

  private readonly modelIds = this.surface.data.modelIds;

  protected readonly isSeveral = this.modelIds.length > 1;

  /** What the last try sent, for the message after it. */
  private sent: BulkChange | null = null;

  protected readonly models = createResource<string[], SelectableModel[]>({
    params: () => this.modelIds,
    load: (ids) => this.selectedModels.load(ids, this.surface.data.known),
  });

  protected readonly tags = createResource({
    params: () => 'tags',
    load: () => this.api.get('/api/v1/library/tags'),
  });

  protected readonly form = createEditForm<TagValues, BulkAnswer>({
    id: `library-tags-${hashOf(this.modelIds)}`,
    record: { values: { add: [], remove: [], word: '' }, version: null },
    fields: {
      add: { label: 'Added tags', noun: 'the added tags', plural: true },
      remove: { label: 'Removed tags', noun: 'the removed tags', plural: true },
      word: { label: 'Add tags', noun: 'the tag' },
    },
    rules: (path) => {
      validate(path.word, ({ value }) =>
        isTooLong(value())
          ? {
              kind: 'long',
              message: TAG_TOO_LONG,
            }
          : undefined,
      );
    },
    send: (request) => {
      this.sent = this.changeOf(request.values);

      return this.sent.send(this.modelIds, request.idempotencyKey);
    },
    readStored: (result) => of(result as unknown as BulkAnswer),
    whenClosed: {
      name: () => 'the tags',
      about: 'Tags',
      reopen: this.surface.data.reopen,
      saved: (answer) => this.report(answer),
    },
    onSaved: (answer) => {
      this.surface.close();
      this.report(answer);
    },
  });

  protected readonly names = computed(() => {
    const models = this.models.data() ?? [];
    const shown = models.slice(0, MOST_NAMES).map((model) => model.name);
    const more = models.length - shown.length;

    return more > 0 ? `${shown.join(' · ')} and ${more} more` : shown.join(' · ');
  });

  /** The tags of the models without those being removed, then the new ones. */
  protected readonly chips = computed(() => {
    const { add, remove } = this.form.values();
    const present = tagsOn(this.models.data() ?? []).filter(
      (tag) => !remove.some((name) => sameTag(name, tag.name)),
    );
    const total = this.modelIds.length;
    const added = add.filter((name) => !present.some((tag) => sameTag(tag.name, name)));

    return [
      ...present.map((tag) => {
        // Picked again for the models that don't have it yet.
        const count = add.some((name) => sameTag(name, tag.name)) ? total : tag.count;

        return { name: tag.name, note: this.isSeveral ? `${count} of ${total}` : '' };
      }),
      ...added.map((name) => ({ name, note: 'new' })),
    ];
  });

  protected readonly unsaved = computed(() => {
    if (!this.form.changed() || this.form.noAnswer()) {
      return null;
    }

    const { add, remove, word } = this.form.values();

    return tagChangeSentence(tagsToAdd(add, word).length, remove.length, this.modelIds.length);
  });

  protected add(words: readonly string[]): void {
    this.form.fields.add().value.update((add) => words.reduce(tagsToAdd, add));
    this.form.fields
      .remove()
      .value.update((remove) => remove.filter((name) => !words.some((w) => sameTag(w, name))));
  }

  protected remove(name: string): void {
    if (this.form.saving() || this.form.noAnswer()) {
      return;
    }

    const { add } = this.form.values();

    if (add.some((added) => sameTag(added, name))) {
      this.form.fields.add().value.set(add.filter((added) => !sameTag(added, name)));
    }

    if (tagsOn(this.models.data() ?? []).some((tag) => sameTag(tag.name, name))) {
      this.form.fields.remove().value.update((remove) => [...remove, name]);
    }
  }

  protected save(editor: EditFormDirective): void {
    if (!this.form.changed()) {
      this.surface.close();
      return;
    }

    void editor.save();
  }

  /** What these values of the form change: the word still in the field counts as a tag. */
  private changeOf({ add, remove, word }: TagValues): BulkChange {
    const added = tagsToAdd(add, word);

    // A tag that was crossed off and typed again stays: the server removes after it adds.
    const removed = remove.filter((name) => !added.some((other) => sameTag(other, name)));

    return {
      action: { kind: 'tags', added, removed },
      modelIds: this.modelIds,
      send: (modelIds, idempotencyKey) =>
        this.api.post('/api/v1/library/bulk/tags', {
          body: { model_ids: modelIds, add: added, remove: removed },
          idempotencyKey,
        }),
    };
  }

  /** After a reload nothing was sent from here, and the restored values say what was. */
  private report(answer: BulkAnswer): void {
    this.bulk.report(this.sent ?? this.changeOf(this.form.values()), answer);
  }
}
