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

import { OpenSurface } from '../../surface/open-surface';
import { FORM_CHECKS, FormChecks } from '../fields/field-base';
import { AnyEditForm } from './edit-form-types';
import { SUBMIT_HOST, SubmitFeedback } from './submit-feedback';
import { submitsOnEnter } from './submit-feedback-directive';

/** What "Keep editing" goes back to: the fields, not the buttons and messages between them. */
const FIELD_CONTROLS =
  'input, textarea, [role=radio], [role=switch], [aria-haspopup], [aria-pressed]';

/** One submission path for signal forms, including footer buttons outside the form. */
@Directive({
  selector: 'form[appEditForm]',
  exportAs: 'appEditForm',
  providers: [
    { provide: FORM_CHECKS, useExisting: EditFormDirective },
    { provide: SUBMIT_HOST, useExisting: EditFormDirective },
  ],
  host: {
    novalidate: '',
    '(submit)': 'onSubmit($event)',
    '(keydown)': 'onKey($event)',
    '(focusin)': 'onFocusIn($event)',
  },
})
export class EditFormDirective implements FormChecks {
  readonly form = input.required<AnyEditForm>({ alias: 'appEditForm' });

  /** Compatibility for unmigrated forms that still describe an external hold. */
  readonly saveUnavailable = input(false);

  readonly attempts = computed(() => this.form().attempts());

  /** Also without an answer: a second try may not go out with other values. */
  readonly locked = computed(() => this.form().saving() || this.form().noAnswer());

  /** The last save found mistakes in a long form. */
  readonly needsSummary = signal(false);

  private readonly element = inject<ElementRef<HTMLFormElement>>(ElementRef).nativeElement;

  private readonly injector = inject(Injector);

  private readonly surface = inject(OpenSurface, { optional: true });

  readonly submitRows = input<Readonly<Record<string, readonly string[]>>>({});
  readonly submission = new SubmitFeedback({
    unchanged: () => this.form().unchangedEdit?.() ?? false,
    finish: () => this.surface?.close(),
    noAnswer: () => this.form().noAnswer(),
    checkAgain: () => this.form().checkAgain?.(),
    problem: () => this.form().problem(),
    rows: this.submitRows,
    revision: () => this.form().values?.(),
    issues: () =>
      this.attempts()
        ? this.form()
            .mistakes()
            .map(({ field, message, text, focus }) => ({
              field,
              message: message ?? text,
              focus,
            }))
        : [],
    submit: async (tokens) => {
      const outcome = await this.form().save(tokens);
      this.needsSummary.set(outcome === 'invalid');
    },
  });
  readonly feedback = () => this.submission;

  constructor() {
    this.followLateMistakes();
    effect(() => {
      const problem = this.form().problem();

      untracked(() => this.submission.follow(problem));
    });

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

  async save(): Promise<void> {
    if (this.saveUnavailable() && !this.form().noAnswer() && !this.form().mistakes().length) {
      const action = this.element.querySelector<HTMLElement>('.pri[aria-describedby]');
      const id = action?.getAttribute('aria-describedby');
      const reason = id ? this.element.ownerDocument.getElementById(id) : null;

      this.submission.notice.set(
        reason?.textContent?.trim() || this.form().problem()?.detail || 'Saving is unavailable.',
      );
      reason?.scrollIntoView?.({ block: 'center' });
      this.submission.present(false);
      return;
    }

    await this.submission.submit();
  }

  protected onSubmit(event: Event): void {
    event.preventDefault();
    void this.save();
  }

  protected onKey(event: KeyboardEvent): void {
    if (submitsOnEnter(event)) {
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
        this.needsSummary.set(true);
        this.submission.present(isHere);
      });
    });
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
    this.needsSummary.set(true);
    this.submission.present();
  }

  /** The buttons of a question about a newer version are gone, and the focus with them. */
  private restoreFocus(): void {
    if (document.activeElement === document.body) {
      this.form().focusLastField();
    }
  }
}
