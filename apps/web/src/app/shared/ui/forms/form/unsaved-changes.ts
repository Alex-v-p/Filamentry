import { Injectable, Signal, computed, signal } from '@angular/core';

import { joinNouns } from './merge';

/** A form that can hold changes nobody saved yet. */
export interface UnsavedForm {
  readonly changed: Signal<boolean>;

  /** What changed, in words: "the name", "the weight". */
  readonly changedNouns: Signal<readonly string[]>;

  /** What the form is about: "Black E". */
  readonly subject: string;

  /** Puts the loaded values back. */
  discard(): void;

  /** For "Keep editing". */
  focusLastField(): void;
}

/** Every open form with changes. The leave guard reads it before a page goes away (P7.10, P19). */
@Injectable({ providedIn: 'root' })
export class UnsavedChanges {
  private readonly forms = signal<readonly UnsavedForm[]>([]);

  private readonly changedForms = computed(() => this.forms().filter((form) => form.changed()));

  readonly any = computed(() => this.changedForms().length > 0);

  /** "You changed the name and the weight of Black E." Empty without changes. */
  readonly sentence = computed(() =>
    this.changedForms()
      .map(({ changedNouns, subject }) => {
        const about = subject ? ` of ${subject}` : '';

        return `You changed ${joinNouns(changedNouns())}${about}.`;
      })
      .join(' '),
  );

  /** Returns a function that takes the registration back. */
  register(form: UnsavedForm): () => void {
    this.forms.update((forms) => [...forms, form]);

    return () => this.forms.update((forms) => forms.filter((other) => other !== form));
  }

  /** "Discard changes": also keeps them from being stored when the session ends next. */
  discardAll(): void {
    this.changedForms().forEach((form) => form.discard());
  }

  focusLastField(): void {
    this.changedForms().at(-1)?.focusLastField();
  }
}
