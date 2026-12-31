/** "What did you print?": a name, or a model of the library with its plate or revision. */
import { Component, computed, inject, input, linkedSignal, output, signal } from '@angular/core';
import { forkJoin, map, tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { ErrorText } from '../../ui/forms';
import { Icon } from '../../ui/icon/icon';
import type { PrintedThing } from './answers';
import { ModelRow, PrintedOption, printedOptions } from './printed-choice';

const MOST_SHOWN = 8;

@Component({
  selector: 'app-printed-field',
  imports: [ErrorText, Icon],
  host: { class: 'field' },
  template: `
    <label for="printed-name">Model or name (optional)</label>

    <div class="input gap-2" [class.err]="error()">
      <app-icon name="search" />

      <input
        id="printed-name"
        type="text"
        autocomplete="off"
        maxlength="300"
        placeholder="Find a model or part"
        data-printed-name
        [readOnly]="locked()"
        [value]="text()"
        [attr.aria-invalid]="error() ? true : null"
        (focus)="search()"
        (click)="search()"
        (input)="type($event)"
      />
    </div>

    @if (error()) {
      <app-error-text role="alert">{{ error() }}</app-error-text>
    }

    @if (chosen()?.modelId || chosen()?.plateId || chosen()?.revisionId) {
      <p class="s m">{{ libraryNote() }}</p>
    } @else if (chosen() && !isSearching()) {
      <p class="s m">Not in your library. You can link it later</p>
    }

    @if (modelId()) {
      @if (choices.status() === 'failed') {
        <p class="st bad" role="alert"><app-icon name="warn" />Search didn’t work</p>

        <button type="button" class="btn sm self-start" (click)="choices.reload()">
          Try again
        </button>
      } @else {
        <ul class="col g4" aria-label="Which plate or part">
          @for (option of choices.data()?.options ?? []; track $index) {
            <li>
              <button type="button" class="btn quiet w-full justify-start" (click)="take(option)">
                {{ option.label }}
              </button>
            </li>
          }
        </ul>
      }
    } @else if (isSearching()) {
      <ul class="col g4" aria-label="Models and parts">
        @if (found.status() === 'failed') {
          <li class="col g8">
            <p class="st bad" role="alert"><app-icon name="warn" />Search didn’t work</p>

            <button type="button" class="btn sm self-start" (click)="found.reload()">
              Try again
            </button>
          </li>
        }

        @for (model of found.data()?.items ?? []; track model.id) {
          <li>
            <button type="button" class="btn quiet w-full justify-start" (click)="choose(model)">
              {{ model.name }}
            </button>
          </li>
        }

        @if (!text().trim() && found.data()?.items?.length) {
          <li class="s m order-first">Recent models</li>
        }
        @if (text().trim() && found.data() && !found.data()!.items.length) {
          <li>
            <p class="b">Nothing matches “{{ text().trim() }}”</p>
          </li>
        }

        @if (text().trim()) {
          <li>
            <button type="button" class="btn quiet w-full justify-start" (click)="useName()">
              <app-icon name="plus" />
              Use “{{ text().trim() }}” without a model
            </button>
          </li>
        }
      </ul>
    }
  `,
})
export class PrintedField {
  readonly chosen = input<PrintedThing | undefined>(undefined);

  /** The model that the form was opened from. */
  readonly startModelId = input<string | null>(null);

  readonly locked = input(false);

  readonly error = input<string | null>(null);

  readonly changed = output<PrintedThing>();

  private readonly api = inject(ApiClient);

  protected readonly text = linkedSignal(() => this.chosen()?.name ?? '');

  protected readonly modelId = linkedSignal(() => this.startModelId());

  /** Opened from a plate, the name is that of the plate already and there is no detail. */
  protected readonly libraryNote = computed(() => {
    const detail = this.chosen()?.detail;

    return detail ? `${detail}, from your library` : 'From your library';
  });

  private readonly isTyping = signal(false);

  protected readonly isSearching = computed(() => this.isTyping());

  protected readonly found = createResource({
    params: () => (this.isSearching() ? this.text().trim() : undefined),
    load: (text) =>
      this.api.get('/api/v1/catalogue/models', {
        query: { text, limit: MOST_SHOWN, ...(!text ? { sort: 'recent' as const } : {}) },
      }),
    keepPrevious: true,
  });

  protected readonly choices = createResource({
    params: () => this.modelId() ?? undefined,
    load: (model_id) =>
      forkJoin({
        model: this.api.get('/api/v1/library/models/{model_id}', { path: { model_id } }),
        plates: this.api.get('/api/v1/imports/models/{model_id}/plates', { path: { model_id } }),
      }).pipe(
        map(({ model, plates }) => ({ options: printedOptions(model, plates.plates) })),
        // One choice is no question.
        tap(({ options }) => {
          if (
            options.length === 1 &&
            !this.locked() &&
            this.modelId() === model_id &&
            !this.chosen()?.plateId &&
            !this.chosen()?.revisionId
          ) {
            this.take(options[0]);
          }
        }),
      ),
  });

  readonly pickingOnlyPlate = computed(
    () =>
      !!this.modelId() &&
      !this.chosen()?.plateId &&
      !this.chosen()?.revisionId &&
      this.choices.status() === 'loading',
  );
  protected search(): void {
    if (!this.locked() && !this.text() && !this.modelId()) this.isTyping.set(true);
  }

  protected type(event: Event): void {
    if (this.locked()) {
      return;
    }

    const name = (event.target as HTMLInputElement).value;

    this.text.set(name);
    this.isTyping.set(true);
    this.modelId.set(null);
    this.changed.emit({ name, detail: '' });
  }

  protected choose(model: ModelRow): void {
    if (!this.locked()) {
      this.isTyping.set(false);
      this.modelId.set(model.id);
      this.changed.emit({ modelId: model.id, name: model.name, detail: '' });
    }
  }

  protected take(option: PrintedOption): void {
    if (this.locked()) {
      return;
    }
    const modelId = this.modelId() ?? undefined;
    this.modelId.set(null);
    this.isTyping.set(false);
    this.changed.emit({ ...option.printed, modelId });
  }

  protected useName(): void {
    if (!this.locked()) {
      this.isTyping.set(false);
      this.changed.emit({ name: this.text().trim(), detail: '' });
    }
  }
}
