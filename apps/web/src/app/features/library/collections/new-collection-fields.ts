/** The "New collection" step inside the picker: the same dialog, with one field. */
import {
  Component,
  DestroyRef,
  afterNextRender,
  computed,
  inject,
  output,
  viewChild,
} from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { Router } from '@angular/router';

import { EditFormDirective, SubmitFieldDirective, TextField } from '../../../shared/ui/forms';
import { Surfaces, UnsavedChanges } from '../../../shared/ui/surface';
import { LibraryChanges } from '../tags/library-changes';
import { createNameForm } from '../tags/name-form';
import { newCollectionForm, openNewCollectionDialog, reportCreated } from './new-collection';

export interface MadeCollection {
  id: string;

  name: string;
}

@Component({
  selector: 'app-new-collection-fields',
  imports: [EditFormDirective, FormField, SubmitFieldDirective, TextField],
  // The picker asks before the step's name is lost, with its own sentence; registered twice it
  // would be named twice.
  providers: [{ provide: UnsavedChanges, useValue: { register: () => () => undefined } }],
  template: `
    <form class="col g12" [appEditForm]="form">
      <app-text-field
        appSubmitField="name"
        label="Name"
        [formField]="form.fields.name"
        hint="For example a room or a project"
      />

    </form>
  `,
  host: { class: 'block' },
})
export class NewCollectionFields {
  readonly made = output<MadeCollection>();

  private readonly services = {
    surfaces: inject(Surfaces),
    changes: inject(LibraryChanges),
    router: inject(Router),
  };

  private readonly editor = viewChild(EditFormDirective);

  readonly feedback = computed(() => this.editor()?.submission ?? null);

  private readonly input = viewChild.required(TextField);

  /** The step or the picker was left; a save that ends after that reports itself. */
  private isClosed = false;

  private readonly closing = inject(DestroyRef).onDestroy(() => (this.isClosed = true));

  private readonly nameForm = createNameForm(
    newCollectionForm(
      (name, idempotencyKey) => this.services.changes.createCollection(name, idempotencyKey),
      (change, name) => {
        if (this.isClosed) {
          reportCreated(this.services, change, name);
          return;
        }

        this.services.changes.changed();
        this.made.emit({ id: change.id, name });
      },
      // The picker's step is gone by then, so the dialog of its own comes back.
      () => openNewCollectionDialog(this.services),
    ),
  );

  readonly form = this.nameForm.form;

  constructor() {
    afterNextRender(() => this.input().focus());
  }

  save(): void {
    void this.editor()?.save();
  }
}
