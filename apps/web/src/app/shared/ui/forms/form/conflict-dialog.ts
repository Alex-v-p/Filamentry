import {
  Component,
  DestroyRef,
  ElementRef,
  afterNextRender,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';

import { Button } from '../../button/button';
import { SurfaceFrame, SurfaceMain, SurfaceOther, SurfaceRef, injectSurface } from '../../surface';
import { FORM_SURFACES } from '../pickers/form-surfaces';
import { ConflictValues } from './conflict-views';
import { AnyEditForm } from './edit-form-types';
import { SaveProblem } from './form-messages';

export interface ConflictDialogOptions {
  /** "These hours changed on another device" */
  title: string;

  /** "The hours", for when saving fails. */
  what: string;
}

export interface ConflictDialogData {
  what: string;
  form: AnyEditForm;
}

/** Both sides changed the same fields, on a page (P10.13). Content of a `dialog` surface. */
@Component({
  selector: 'app-conflict-dialog',
  imports: [Button, ConflictValues, SaveProblem, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <app-conflict-values [form]="data.form" [inDialog]="true" />

      <app-save-problem
        surfaceNote
        class="w-full empty:hidden"
        [form]="data.form"
        [what]="data.what"
      />

      <button
        appButton
        surfaceOther
        [unavailable]="data.form.saving()"
        (click)="surface.requestClose()"
      >
        {{ data.form.noAnswer() ? 'Close' : 'Cancel' }}
      </button>

      <button
        appButton
        surfaceOther
        [saving]="data.form.saving() && chosen() === 'other'"
        [unavailable]="isBusy() && chosen() !== 'other'"
        (click)="choose('other')"
      >
        Use the other
      </button>

      <button
        appButton
        surfaceMain
        kind="primary"
        [saving]="data.form.saving() && chosen() === 'mine'"
        [unavailable]="isBusy() && chosen() !== 'mine'"
        (click)="choose('mine')"
      >
        Use mine
      </button>
    </app-surface-frame>
  `,
})
export class ConflictDialog {
  protected readonly surface = injectSurface<ConflictDialogData, void>();

  protected readonly data = this.surface.data;

  protected readonly chosen = signal<'mine' | 'other' | null>(null);

  /** Without an answer only the same choice can be sent again. */
  protected readonly isBusy = computed(() => this.data.form.saving() || this.data.form.noAnswer());

  constructor() {
    const surface = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

    // On the title, so that a second Enter chooses nothing. After the surface has set its own focus.
    afterNextRender(() =>
      setTimeout(() => surface.querySelector<HTMLElement>('[data-surface-title]')?.focus()),
    );
  }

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
        data: { what: options.what, form },
      },
    );

    dialog = ref;
    ref.followSaving(form.saving);

    void ref.closed.then(() => {
      // Not when a newer question has its own dialog by now.
      if (dialog !== ref) {
        return;
      }

      // Still asking: closed without an answer, so the form stays and the owner goes on typing. The
      // surface has just given the focus back to the Save button, where Enter would ask again.
      const isUnanswered = form.question() !== null;

      dialog = null;
      form.dismissQuestion();

      if (isUnanswered) {
        form.focusLastField();
      }
    });
  };

  const close = () => {
    dialog?.close();
  };

  effect(() => {
    const hasQuestion = form.question() !== null;

    untracked(() => {
      if (!hasQuestion) {
        close();
      } else if (!dialog?.isOpen()) {
        open();
      }
    });
  });

  inject(DestroyRef).onDestroy(close);
}
