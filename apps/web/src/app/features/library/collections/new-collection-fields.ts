/** The "New collection" step inside the picker: the same dialog, with one field. */
import { Component, afterNextRender, inject, output, viewChild } from '@angular/core';
import { FormField } from '@angular/forms/signals';

import { EditFormDirective, SaveProblem, TextField } from '../../../shared/ui/forms';
import { UnsavedChanges } from '../../../shared/ui/surface';
import { LibraryChanges } from '../tags/library-changes';
import { createNameForm } from '../tags/name-form';
import { newCollectionForm } from './new-collection';

export interface MadeCollection {
  id: string;

  name: string;
}

@Component({
  selector: 'app-new-collection-fields',
  imports: [EditFormDirective, FormField, SaveProblem, TextField],
  // The picker asks before the step's name is lost, with its own sentence; registered twice it
  // would be named twice.
  providers: [{ provide: UnsavedChanges, useValue: { register: () => () => undefined } }],
  template: `
    <form class="col g12" #editor="appEditForm" [appEditForm]="form">
      <app-text-field
        label="Name"
        [formField]="form.fields.name"
        hint="For example a room or a project"
      />

      <app-save-problem [form]="form" what="The collection" />
    </form>
  `,
  host: { class: 'block' },
})
export class NewCollectionFields {
  readonly made = output<MadeCollection>();

  private readonly changes = inject(LibraryChanges);

  private readonly editor = viewChild.required(EditFormDirective);

  private readonly input = viewChild.required(TextField);

  private readonly nameForm = createNameForm(
    newCollectionForm(
      (name, idempotencyKey) => this.changes.createCollection(name, idempotencyKey),
      (change, name) => {
        this.changes.changed();
        this.made.emit({ id: change.id, name });
      },
      () => undefined,
    ),
  );

  readonly form = this.nameForm.form;

  constructor() {
    afterNextRender(() => this.input().focus());
  }

  save(): void {
    void this.editor().save();
  }
}
