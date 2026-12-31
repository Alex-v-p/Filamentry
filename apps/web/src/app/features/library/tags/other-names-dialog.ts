/** "Other names for …" (board G54.8): take names off, add one, save the whole list at once. */
import { Component, computed, inject } from '@angular/core';
import { FormField, validate } from '@angular/forms/signals';
import { catchError, map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions } from '../../../core/saves/save-actions';
import { Button } from '../../../shared/ui/button/button';
import {
  ConflictChoice,
  ConflictValues,
  EditFormDirective,
  SubmitFieldDirective,
  SubmitSummary,
  TextField,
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
import { Toasts } from '../../../shared/ui/toast';
import { LibraryChanges } from './library-changes';
import { LONGEST_NAME } from './name-form';

export type ModelDetail = components['schemas']['ModelDetail'];

export interface OtherNamesData {
  model: ModelDetail;

  reopen: () => void;
}

interface OtherNamesValues {
  names: string[];

  /** The name that is still in the field. */
  word: string;
}

function typedNames(word: string): string[] {
  return word
    .split(',')
    .map((name) => name.trim().replace(/\s+/g, ' '))
    .filter(Boolean);
}

/** Match the library alias key for case, accents, compatibility forms, spaces and units. */
function aliasKey(name: string): string {
  return name
    .toLowerCase()
    .replace(/ß/g, 'ss')
    .replace(/ς/g, 'σ')
    .normalize('NFKD')
    .replace(/\p{M}/gu, '')
    .replace(/(\p{Nd})\s*(mm|cm|kg|g|m)(?![\p{L}\p{N}_])/gu, '$1 $2')
    .trim()
    .replace(/\s+/g, ' ');
}

/** Keep existing names as they are and split the new text on commas. */
export function withName(names: readonly string[], word: string): string[] {
  const combined = [...names];
  const keys = new Set(names.map(aliasKey));

  for (const name of typedNames(word)) {
    const key = aliasKey(name);

    if (!keys.has(key)) {
      keys.add(key);
      combined.push(name);
    }
  }

  return combined;
}

function sameNames(first: readonly string[], second: readonly string[]): boolean {
  return first.length === second.length && first.every((name) => second.includes(name));
}

function tooLong(word: string): boolean {
  return typedNames(word).some((name) => name.length > LONGEST_NAME);
}

@Component({
  selector: 'app-other-names-dialog',
  imports: [
    Button,
    ConflictChoice,
    ConflictValues,
    EditFormDirective,
    FormField,
    Icon,
    MovesFocusOn,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextField,
  ],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <form class="col g12" #editor="appEditForm" [appEditForm]="form">
        <div class="row g8 wrap">
          @for (name of form.values().names; track name) {
            <!-- When it goes, the focus moves to the next one. -->
            <span class="tag min-w-0 max-w-full" data-row>
              <span class="min-w-0 wrap-anywhere">{{ name }}</span>

              <button
                type="button"
                class="flex flex-none items-center justify-center border-0 bg-transparent p-0.5 max-[899px]:min-h-11 max-[899px]:min-w-11"
                appMovesFocusOn
                [attr.aria-label]="'Remove ' + name"
                [attr.aria-disabled]="form.saving() || form.noAnswer() || null"
                (click)="remove(name)"
              >
                <app-icon name="x" [size]="14" />
              </button>
            </span>
          }
        </div>

        <app-text-field
          appSubmitField="word"
          label="Add a name"
          hint="Use commas between names. Press Enter to add them."
          [formField]="form.fields.word"
          (keydown.enter)="addTyped($event, editor)"
        />

        @if (form.question()) {
          <app-conflict-values [inDialog]="true" [form]="form" />
        }
      </form>

      @if (form.question()) {
        <app-conflict-choice surfaceMain [form]="form" what="The names" />
      }

      @if (!form.question()) {
        <app-submit-summary surfaceNote [feedback]="editor.submission" />
      }

      @if (!form.question()) {
        <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
          {{ form.noAnswer() ? 'Close' : 'Cancel' }}
        </button>
      }

      @if (!form.question()) {
        <button
          surfaceMain
          appButton
          kind="primary"
          busyText="Saving"
          [saving]="form.saving()"
          (click)="save(editor)"
        >
          Save names
        </button>
      }
    </app-surface-frame>
  `,
})
export class OtherNamesDialog {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly changes = inject(LibraryChanges);

  private readonly toasts = inject(Toasts);

  protected readonly surface = injectSurface<OtherNamesData>();

  /**
   * The model as last read. A save sends all its other values too, so they have to belong to the
   * version that is sent: a newer version replaces the whole record.
   */
  private model = this.surface.data.model;

  private submitted: { before: ModelDetail; names: string[] } | null = null;

  protected readonly form = createEditForm<OtherNamesValues, ModelDetail | null>({
    id: `library-other-names-${this.model.id}`,
    record: { values: { names: this.model.aliases, word: '' }, version: this.model.version },
    fields: {
      names: {
        label: 'Other names',
        noun: 'the names',
        plural: true,
        show: (names) => names.join(', ') || 'None',
      },
      word: { label: 'Add a name', noun: 'the name' },
    },
    rules: (path) => {
      validate(path.word, ({ value }) =>
        tooLong(value())
          ? { kind: 'length', message: `A name has at most ${LONGEST_NAME} characters.` }
          : null,
      );
    },
    send: (request) => {
      const { names, word } = request.values;
      const next = withName(names, word);

      this.submitted = { before: this.model, names: next };

      return this.writeNames(this.model, request.version!, next, request.idempotencyKey);
    },
    readStored: () =>
      this.api
        .get('/api/v1/library/models/{model_id}', { path: { model_id: this.model.id } })
        .pipe(catchError(() => of(null))),
    readCurrent: () =>
      this.api.get('/api/v1/library/models/{model_id}', { path: { model_id: this.model.id } }).pipe(
        map((current) => {
          this.model = current;

          return {
            values: { names: current.aliases, word: '' },
            version: current.version,
            changedAt: null,
          };
        }),
      ),
    whenClosed: {
      name: () => `the other names of ${this.model.name}`,
      about: 'Other names',
      reopen: this.surface.data.reopen,
      saved: (current) => this.saved(current),
    },
    onSaved: (current) => {
      this.surface.close();
      this.saved(current);
    },
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer()
      ? `The other names of ${this.model.name} aren’t saved.`
      : null,
  );

  protected addTyped(event: Event, editor: EditFormDirective): void {
    const { word } = this.form.values();

    // With nothing in the field, Enter saves.
    if (!word.trim()) {
      return;
    }

    event.preventDefault();

    if (this.form.saving() || this.form.noAnswer()) {
      return;
    }

    if (tooLong(word)) {
      void editor.save();
      return;
    }

    this.form.fields.names().value.update((names) => withName(names, word));
    this.form.fields.word().value.set('');
  }

  protected remove(name: string): void {
    if (!this.form.saving() && !this.form.noAnswer()) {
      this.form.fields.names().value.update((names) => names.filter((other) => other !== name));
    }
  }

  protected save(editor: EditFormDirective): void {
    const { names, word } = this.form.values();

    if (sameNames(this.model.aliases, withName(names, word))) {
      this.surface.close();
      return;
    }

    void editor.save();
  }

  private writeNames(model: ModelDetail, version: number, names: string[], idempotencyKey: string) {
    return this.api.patch('/api/v1/library/models/{model_id}', {
      path: { model_id: model.id },
      body: {
        version,
        name: model.name,
        description: model.description,
        creator: model.creator,
        origin: model.origin,
        licence: model.licence,
        attribution: model.attribution,
        notes: model.notes,
        aliases: names,
        collections: model.collections,
      },
      idempotencyKey,
    });
  }

  private saved(current: ModelDetail | null): void {
    this.changes.changed();

    const submitted = this.submitted;

    // The returned version must be the one this save made before it can guard an Undo.
    if (
      !current ||
      !submitted ||
      current.version !== submitted.before.version + 1 ||
      sameNames(current.aliases, submitted.before.aliases) ||
      !sameNames(current.aliases, submitted.names)
    ) {
      return;
    }

    this.toasts.success('Other names saved', {
      action: {
        label: 'Undo',
        run: () =>
          void this.saves.run({
            doing: 'undoing the other names',
            notDone: 'Couldn’t undo this.',
            send: (key) => this.writeNames(current, current.version, submitted.before.aliases, key),
            done: () => {
              this.changes.changed();
              return { text: 'Undone' };
            },
          }),
      },
    });
  }
}
