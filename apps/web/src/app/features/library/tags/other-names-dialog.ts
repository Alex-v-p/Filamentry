/** "Other names for …" (board G54.8): take names off, add one, save the whole list at once. */
import { Component, computed, inject } from '@angular/core';
import { FormField, maxLength } from '@angular/forms/signals';
import { map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { Button } from '../../../shared/ui/button/button';
import {
  ConflictChoice,
  ConflictValues,
  EditFormDirective,
  SaveProblem,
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
import { sameTag } from './tag-suggestions';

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

/** The names with the one in the field, once each; capitals don't make a name different. */
export function withName(names: readonly string[], word: string): string[] {
  const name = word.trim();

  if (!name || names.some((other) => sameTag(other, name))) {
    return [...names];
  }

  return [...names, name];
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
    SaveProblem,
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
            <span class="tag" data-row>
              {{ name }}

              <button
                type="button"
                class="flex border-0 bg-transparent p-0.5"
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
          label="Add a name"
          hint="Press Enter to add it. Dutch and English both work."
          [formField]="form.fields.word"
          (keydown.enter)="addTyped($event)"
        />

        @if (form.question()) {
          <app-conflict-values [inDialog]="true" [form]="form" />
        } @else {
          <app-save-problem [form]="form" what="The names" />
        }
      </form>

      @if (form.question()) {
        <app-conflict-choice surfaceMain [form]="form" what="The names" />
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

  private readonly changes = inject(LibraryChanges);

  private readonly toasts = inject(Toasts);

  protected readonly surface = injectSurface<OtherNamesData>();

  /**
   * The model as last read. A save sends all its other values too, so they have to belong to the
   * version that is sent: a newer version replaces the whole record.
   */
  private model = this.surface.data.model;

  protected readonly form = createEditForm<OtherNamesValues, unknown>({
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
      maxLength(path.word, LONGEST_NAME, {
        message: `A name has at most ${LONGEST_NAME} characters.`,
      });
    },
    send: (request) => {
      const { names, word } = request.values;
      const model = this.model;

      return this.api.patch('/api/v1/library/models/{model_id}', {
        path: { model_id: model.id },
        body: {
          version: request.version!,
          name: model.name,
          description: model.description,
          creator: model.creator,
          origin: model.origin,
          licence: model.licence,
          attribution: model.attribution,
          notes: model.notes,
          aliases: withName(names, word),
          collections: model.collections,
        },
        idempotencyKey: request.idempotencyKey,
      });
    },
    readStored: () => of(null),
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
      saved: () => this.saved(),
    },
    onSaved: () => {
      this.surface.close();
      this.saved();
    },
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer()
      ? `The other names of ${this.model.name} aren’t saved.`
      : null,
  );

  protected addTyped(event: Event): void {
    const { word } = this.form.values();

    // With nothing in the field, Enter saves.
    if (!word.trim() || word.trim().length > LONGEST_NAME) {
      return;
    }

    event.preventDefault();
    this.form.fields.names().value.update((names) => withName(names, word));
    this.form.fields.word().value.set('');
  }

  protected remove(name: string): void {
    if (!this.form.saving() && !this.form.noAnswer()) {
      this.form.fields.names().value.update((names) => names.filter((other) => other !== name));
    }
  }

  protected save(editor: EditFormDirective): void {
    if (!this.form.changed()) {
      this.surface.close();
      return;
    }

    void editor.save();
  }

  /** The answer names no entry of the history, so there is no Undo here. */
  private saved(): void {
    this.changes.changed();
    this.toasts.success('Other names saved');
  }
}
