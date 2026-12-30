/** Board G51.7: the models that aren't in the collection yet, with a search and ticks. */
import { Component, computed, inject, linkedSignal, signal } from '@angular/core';
import { validate } from '@angular/forms/signals';
import { Observable, of, switchMap } from 'rxjs';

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
import { ShowMore } from '../../../shared/ui/lists/show-more';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import type { ModelSummary } from '../data/library-types';
import { BulkActions, BulkAnswer, BulkChange } from '../select/bulk-actions';
import { ModelPreview } from '../tiles/model-preview';

export interface AddModelsData {
  collection: { id: string; name: string };

  reopen: () => void;
}

/** 24 at a time (D1, "Add models"). */
const AT_ONCE = 24;

const MODELS_PER_REQUEST = 200;

@Component({
  selector: 'app-add-models-dialog',
  imports: [
    Button,
    EditFormDirective,
    Icon,
    ModelPreview,
    ShowMore,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <form class="col g12" #editor="appEditForm" [appEditForm]="form">
        <label appSubmitField="add" class="search">
          <app-icon name="search" />

          <input
            #find
            type="search"
            form=""
            aria-label="Find a model"
            placeholder="Find a model"
            [value]="search()"
            (input)="search.set(find.value)"
            (keydown.enter)="$event.preventDefault()"
          />
        </label>

        @if (models.problem()) {
          <p class="s" role="alert">The models didn’t load.</p>

          <button type="button" class="btn sm self-start" (click)="models.reload()">
            Try again
          </button>
        } @else if (models.data()?.length === 0 && !search().trim()) {
          <p class="s m">All your models are already in {{ data.collection.name }}.</p>
        }

        <div class="col">
          @for (model of shown(); track model.id) {
            <label class="check">
              <input
                type="checkbox"
                [checked]="form.values().add.includes(model.id)"
                [attr.aria-disabled]="form.saving() || form.noAnswer() || null"
                (click)="$event.preventDefault(); toggle(model.id)"
              />

              <span class="tile h-10 w-14 flex-none">
                <app-model-preview [model]="model" />
              </span>

              <span class="min-w-0 [overflow-wrap:anywhere]">
                {{ model.name }}

                @if (model.collections.length > 0) {
                  <span class="s m block">In {{ model.collections[0].name }}</span>
                }
              </span>
            </label>
          }
        </div>

        @if (total() > shown().length) {
          <app-show-more
            noun="models"
            endText=""
            [shown]="shown().length"
            [total]="total()"
            (more)="limit.set(limit() + 24)"
          />
        }

        <p class="s m">They also stay in the collections they’re in now.</p>
      </form>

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
        (click)="editor.save()"
      >
        {{ buttonText() }}
      </button>
    </app-surface-frame>
  `,
})
export class AddModelsDialog {
  private readonly api = inject(ApiClient);

  private readonly bulk = inject(BulkActions);

  protected readonly surface = injectSurface<AddModelsData>();

  protected readonly data = this.surface.data;

  protected readonly search = signal('');

  /** A new search starts at the first 24; the ticks stay. */
  protected readonly limit = linkedSignal({ source: this.search, computation: () => AT_ONCE });

  private sent: BulkChange | null = null;

  /** Last opened first, without archived models and those that are in the collection. */
  protected readonly models = createResource<string, ModelSummary[]>({
    params: () => this.search().trim(),
    load: (text) => this.read(text, 0, []),
    keepPrevious: true,
  });

  protected readonly total = computed(() => this.models.data()?.length ?? 0);

  protected readonly shown = computed(() => (this.models.data() ?? []).slice(0, this.limit()));

  protected readonly form = createEditForm<{ add: string[] }, BulkAnswer>({
    id: `library-add-models-${this.data.collection.id}`,
    record: { values: { add: [] }, version: null },
    fields: { add: { label: 'Models', noun: 'the models', plural: true } },
    rules: (path) =>
      validate(path.add, ({ value }) =>
        value().length ? null : { kind: 'required', message: 'Tick a model first.' },
      ),
    send: (request) => {
      this.sent = this.change(request.values.add);

      return this.sent.send(request.values.add, request.idempotencyKey);
    },
    readStored: (result) => of(result as unknown as BulkAnswer),
    whenClosed: {
      name: () => 'the models',
      about: 'Add models',
      reopen: this.data.reopen,
      saved: (answer) => this.report(answer),
    },
    onSaved: (answer) => {
      this.surface.close();
      this.report(answer);
    },
  });

  protected readonly buttonText = computed(() => {
    const count = this.form.values().add.length;

    if (count === 0) {
      return 'Add models';
    }

    return count === 1 ? 'Add 1 model' : `Add ${count} models`;
  });

  protected readonly unsaved = computed(() => {
    const count = this.form.values().add.length;

    return count > 0 && !this.form.noAnswer()
      ? `You ticked ${count === 1 ? '1 model' : `${count} models`} that aren’t added yet.`
      : null;
  });

  protected toggle(modelId: string): void {
    if (this.form.saving() || this.form.noAnswer()) {
      return;
    }

    this.form.fields
      .add()
      .value.update((ids) =>
        ids.includes(modelId) ? ids.filter((id) => id !== modelId) : [...ids, modelId],
      );
  }

  private read(text: string, offset: number, before: ModelSummary[]): Observable<ModelSummary[]> {
    const query = {
      text: text || null,
      sort: 'recent' as const,
      offset,
      limit: MODELS_PER_REQUEST,
    };

    return this.api.get('/api/v1/catalogue/models', { query }).pipe(
      switchMap((page) => {
        const outside = page.items.filter(
          (model) => !model.collections.some((one) => one.id === this.data.collection.id),
        );
        const found = [...before, ...outside];
        const next = offset + page.items.length;

        return page.items.length === 0 || next >= page.total
          ? of(found)
          : this.read(text, next, found);
      }),
    );
  }

  private change(modelIds: string[]): BulkChange {
    const { id, name } = this.data.collection;

    return {
      action: { kind: 'collections', added: [name], removed: [] },
      modelIds,
      send: (ids, idempotencyKey) =>
        this.api.post('/api/v1/library/bulk/collections', {
          body: { model_ids: ids, add: [id], remove: [] },
          idempotencyKey,
        }),
    };
  }

  private report(answer: BulkAnswer): void {
    this.bulk.report(this.sent ?? this.change([]), answer);
  }
}
