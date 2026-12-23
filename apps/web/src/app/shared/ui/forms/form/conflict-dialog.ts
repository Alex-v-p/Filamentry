import { Component, DestroyRef, effect, inject, signal, untracked } from '@angular/core';

import { Button } from '../../button/button';
import { SurfaceRef } from '../../surface/surface-types';
import { FORM_SURFACES, injectSurfaceData } from '../pickers/form-surfaces';
import { ConflictValues } from './conflict-views';
import { AnyEditForm } from './edit-form-types';
import { SaveProblem } from './form-messages';

export interface ConflictDialogOptions {
  /** "These hours changed on another device" */
  title: string;

  /** "The hours", for when saving fails. */
  what: string;
}

export interface ConflictDialogData extends ConflictDialogOptions {
  form: AnyEditForm;
  cancel: () => void;
}

/** Both sides changed the same fields, on a page (P10.13). Content of a `dialog` surface. */
@Component({
  selector: 'app-conflict-dialog',
  imports: [Button, ConflictValues, SaveProblem],
  template: `
    <div class="flex flex-col gap-4.5">
      <app-conflict-values [form]="data.form" [inDialog]="true" />

      <app-save-problem class="empty:hidden" [form]="data.form" [what]="data.what" />

      <div class="flex flex-wrap justify-end gap-3 pt-1.5">
        <button appButton kind="quiet" [unavailable]="data.form.saving()" (click)="data.cancel()">
          Cancel
        </button>

        <button
          appButton
          [saving]="data.form.saving() && chosen() === 'other'"
          [unavailable]="data.form.saving() && chosen() !== 'other'"
          (click)="choose('other')"
        >
          Use the other
        </button>

        <button
          appButton
          data-surface-focus
          kind="primary"
          [saving]="data.form.saving() && chosen() === 'mine'"
          [unavailable]="data.form.saving() && chosen() !== 'mine'"
          (click)="choose('mine')"
        >
          Use mine
        </button>
      </div>
    </div>
  `,
})
export class ConflictDialog {
  protected readonly data = injectSurfaceData<ConflictDialogData>();

  protected readonly chosen = signal<'mine' | 'other' | null>(null);

  protected choose(choice: 'mine' | 'other'): void {
    this.chosen.set(choice);
    void (choice === 'mine' ? this.data.form.useMine() : this.data.form.useOther());
  }
}

/**
 * For a form on a page: asks in a dialog whenever the form has a question, and closes it when the
 * question is answered. Cancel and Escape go back to the form. Call in an injection context.
 */
export function askConflictsInDialog(form: AnyEditForm, options: ConflictDialogOptions): void {
  const surfaces = inject(FORM_SURFACES);
  let dialog: SurfaceRef<void> | null = null;

  const open = () => {
    const ref: SurfaceRef<void> = surfaces.open<ConflictDialog, ConflictDialogData>(
      ConflictDialog,
      {
        kind: 'dialog',
        title: options.title,
        data: { ...options, form, cancel: () => ref.close() },
      },
    );

    dialog = ref;

    void ref.closed.then(() => {
      dialog = null;
      form.dismissQuestion();
    });
  };

  const close = () => {
    dialog?.setSaving(false);
    dialog?.close();
  };

  effect(() => {
    const hasQuestion = form.question() !== null;

    untracked(() => {
      if (!hasQuestion) {
        close();
      } else if (!dialog) {
        open();
      }
    });
  });

  effect(() => {
    const isSaving = form.saving();

    untracked(() => dialog?.setSaving(isSaving));
  });

  inject(DestroyRef).onDestroy(close);
}
