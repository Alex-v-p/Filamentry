import {
  Directive,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';

import { FORM_CHECKS, FormChecks } from '../fields/field-base';
import { AnyEditForm } from './edit-form-types';

const MOST_FIELDS_WITHOUT_SUMMARY = 6;

/** What "Keep editing" goes back to: the fields, not the buttons and messages between them. */
const FIELD_CONTROLS =
  'input, textarea, [role=radio], [role=switch], [aria-haspopup], [aria-pressed]';

/** Inputs where Enter has its own meaning. */
const NOT_ONE_LINE = new Set(['checkbox', 'radio', 'button', 'submit', 'file']);

/**
 * Ties a `<form>` to its `EditForm`: Enter saves in a one-line field, Ctrl or Cmd with Enter in a
 * text area. After saving with mistakes the focus goes to the first wrong field, or to the list on
 * top (`<app-mistake-summary>`) when the form is long.
 */
@Directive({
  selector: 'form[appEditForm]',
  exportAs: 'appEditForm',
  providers: [{ provide: FORM_CHECKS, useExisting: EditFormDirective }],
  host: {
    novalidate: '',
    '(submit)': 'onSubmit($event)',
    '(keydown)': 'onKey($event)',
    '(focusin)': 'onFocusIn($event)',
  },
})
export class EditFormDirective implements FormChecks {
  readonly form = input.required<AnyEditForm>({ alias: 'appEditForm' });

  /** The Save button can't be used now, so Enter doesn't save either. */
  readonly saveUnavailable = input(false);

  readonly attempts = computed(() => this.form().attempts());

  /** Also without an answer: a second try may not go out with other values. */
  readonly locked = computed(() => this.form().saving() || this.form().noAnswer());

  /** The last save found mistakes in a long form. */
  readonly needsSummary = signal(false);

  private readonly element = inject<ElementRef<HTMLFormElement>>(ElementRef).nativeElement;

  private readonly injector = inject(Injector);

  private summary: HTMLElement | null = null;

  constructor() {
    this.followLateMistakes();

    let attemptsBefore: number | null = null;

    effect(() => {
      const hasQuestion = this.form().question() !== null;

      untracked(() => {
        if (hasQuestion) {
          attemptsBefore ??= this.attempts();
        } else if (attemptsBefore !== null) {
          this.leaveQuestion(this.attempts() > attemptsBefore);
          attemptsBefore = null;
        }
      });
    });
  }

  registerSummary(element: HTMLElement | null): void {
    this.summary = element;
  }

  async save(): Promise<void> {
    if (this.saveUnavailable() && !this.form().noAnswer()) {
      return;
    }

    const outcome = await this.form().save();

    if (outcome === 'busy') {
      return;
    }

    if (outcome === 'invalid') {
      this.showMistakes();
    } else {
      this.needsSummary.set(false);
    }
  }

  protected onSubmit(event: Event): void {
    event.preventDefault();
    void this.save();
  }

  protected onKey(event: KeyboardEvent): void {
    // Enter also ends the composing of a character on some keyboards.
    if (event.key !== 'Enter' || event.defaultPrevented || event.isComposing) {
      return;
    }

    const { target } = event;
    const isOneLine = target instanceof HTMLInputElement && !NOT_ONE_LINE.has(target.type);
    const isTextAreaSave =
      target instanceof HTMLTextAreaElement && (event.ctrlKey || event.metaKey);

    if (isOneLine || isTextAreaSave) {
      // The browser would only save by itself when a submit button is inside the form.
      event.preventDefault();
      void this.save();
    }
  }

  protected onFocusIn(event: FocusEvent): void {
    const target = event.target as HTMLElement;

    if (target.matches(FIELD_CONTROLS)) {
      this.form().rememberField(target);
    }
  }

  /** A look-up found them. The focus only moves when it isn't somewhere else by now. */
  private followLateMistakes(): void {
    let before = 0;

    effect(() => {
      const count = this.form().lateMistakes();
      const hasNew = count > before;

      before = count;

      if (!hasNew) {
        return;
      }

      const focused = document.activeElement;
      const isHere = !focused || focused === document.body || this.element.contains(focused);

      untracked(() => {
        if (isHere) {
          this.showMistakes();
        } else {
          this.needsSummary.set(this.isLong());
        }
      });
    });
  }

  private isLong(): boolean {
    const isLongerThanWindow = this.element.offsetHeight > window.innerHeight;

    return this.form().fieldCount > MOST_FIELDS_WITHOUT_SUMMARY || isLongerThanWindow;
  }

  /** The answer to a question can find mistakes too: "Use mine" checks the form like Save. */
  private leaveQuestion(wasChecked: boolean): void {
    if (wasChecked && this.form().mistakes().length > 0) {
      this.showMistakes();
    } else {
      afterNextRender(() => this.restoreFocus(), { injector: this.injector });
    }
  }

  private showMistakes(): void {
    this.needsSummary.set(this.isLong());
    afterNextRender(() => this.focusMistakes(), { injector: this.injector });
  }

  /** The buttons of a question about a newer version are gone, and the focus with them. */
  private restoreFocus(): void {
    if (document.activeElement === document.body) {
      this.form().focusLastField();
    }
  }

  private focusMistakes(): void {
    if (this.needsSummary() && this.summary) {
      this.summary.focus();
      return;
    }

    this.form().mistakes()[0]?.focus();
  }
}
