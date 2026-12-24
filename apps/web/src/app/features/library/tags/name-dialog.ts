/** One name in a dialog: create, rename and save (boards G51, G52, G54). */
import { Component, computed } from '@angular/core';
import { FormField } from '@angular/forms/signals';

import { Button } from '../../../shared/ui/button/button';
import {
  ConflictChoice,
  ConflictValues,
  EditFormDirective,
  SaveProblem,
  TextField,
} from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Existing, NameFormOptions, createNameForm } from './name-form';

export interface NameDialogData extends NameFormOptions {
  /** "Create", "Rename", "Save" */
  button: string;

  busyText: string;

  /** Above the field, such as what a saved search keeps. */
  lead?: string;

  hint?: (typed: string) => string;

  /** What can be done instead when the name is taken. */
  taken?: {
    label: (existing: Existing) => string;

    note?: (existing: Existing) => string;

    /** It takes the place of the main button, such as "Merge into “PETG”". */
    isMain: boolean;

    run: (existing: Existing) => void;
  };
}

@Component({
  selector: 'app-name-dialog',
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
    TextField,
  ],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <form class="col g12" #editor="appEditForm" [appEditForm]="form">
        @if (data.lead) {
          <p class="s m">{{ data.lead }}</p>
        }

        <app-text-field
          label="Name"
          [formField]="form.fields.name"
          [hint]="data.hint?.(form.values().name) ?? ''"
        />

        @if (offer(); as offer) {
          @if (offer.note) {
            <p class="s m">{{ offer.note }}</p>
          }

          @if (!offer.isMain) {
            <button type="button" class="btn sm self-start" (click)="takeOffer()">
              {{ offer.label }}
            </button>
          }
        }

        @if (form.question()) {
          <app-conflict-values [inDialog]="true" [form]="form" />
        } @else {
          <app-save-problem [form]="form" [what]="data.what" />
        }
      </form>

      @if (form.question()) {
        <app-conflict-choice surfaceMain [form]="form" [what]="data.what" />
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
          [busyText]="data.busyText"
          [saving]="form.saving()"
          (click)="save(editor)"
        >
          {{ offer()?.isMain ? offer()?.label : data.button }}
        </button>
      }
    </app-surface-frame>
  `,
})
export class NameDialog {
  protected readonly surface = injectSurface<NameDialogData>();

  protected readonly data = this.surface.data;

  private readonly nameForm = createNameForm({
    ...this.data,
    saved: (change, name) => {
      this.surface.close();
      this.data.saved(change, name);
    },
  });

  protected readonly form = this.nameForm.form;

  /** Gone as soon as another name is typed. */
  protected readonly offer = computed(() => {
    const existing = this.nameForm.existing();
    const taken = this.data.taken;
    const typed = this.form.values().name.trim().toLocaleLowerCase('nl');

    if (!existing || !taken || typed !== existing.name.toLocaleLowerCase('nl')) {
      return null;
    }

    return {
      label: taken.label(existing),
      note: taken.note?.(existing) ?? '',
      isMain: taken.isMain,
    };
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer()
      ? this.data.unsaved(this.form.values().name.trim())
      : null,
  );

  protected takeOffer(): void {
    const existing = this.nameForm.existing();

    if (existing) {
      this.surface.close();
      this.data.taken?.run(existing);
    }
  }

  protected save(editor: EditFormDirective): void {
    if (this.offer()?.isMain) {
      this.takeOffer();
      return;
    }

    // A rename to the same name has nothing to save; a proposed new name does.
    if (this.data.version !== null && !this.form.changed()) {
      this.surface.close();
      return;
    }

    void editor.save();
  }
}

export function openNameDialog(
  surfaces: Surfaces,
  title: string,
  data: NameDialogData,
  origin?: HTMLElement,
): void {
  surfaces.open<NameDialog, NameDialogData>(NameDialog, { kind: 'dialog', title, origin, data });
}
