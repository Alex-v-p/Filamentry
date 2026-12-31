import {
  Directive,
  InjectionToken,
  Signal,
  booleanAttribute,
  computed,
  inject,
  input,
  linkedSignal,
  output,
  signal,
} from '@angular/core';
import { DisabledReason, ValidationError, WithOptionalFieldTree } from '@angular/forms/signals';

import { SubmitFieldDirective } from '../form/submit-field-directive';
import { nextId } from './next-id';

/** What a form tells its fields. Without a form every field stands on its own. */
export interface FormChecks {
  /** Rises when an attempt to save finds mistakes, which shows all of them. */
  readonly attempts: Signal<number>;

  /** The form is being saved: fields show their value and can't be changed. */
  readonly locked: Signal<boolean>;
}

export const FORM_CHECKS = new InjectionToken<FormChecks>('FORM_CHECKS');

/** A mistake with its own short text for the list on top of a long form (P7.5). */
export interface FieldMistake extends ValidationError {
  summary?: string;
}

/** Text that can't be read as a value: the form has a change that its values don't show. */
export interface TypedMistake extends FieldMistake {
  /** What is in the field, for messages that quote it. */
  typed: string;
}

/** `typed` can be several parts, such as hours and minutes; empty ones are left out. */
export function typedMistake(message: string, ...typed: readonly string[]): TypedMistake {
  return { kind: 'typed', message, typed: typed.filter((part) => part !== '').join(' ') };
}

const LOCKED_CLASSES = 'border-line bg-hover text-ink-2';

/**
 * The label, texts and states that every field shares. Subclasses add `value` (or `checked`), so
 * they work with `[formField]` of Angular's signal forms and also on their own.
 *
 * Nothing is marked wrong while typing: a mistake shows on leaving the field or on saving, and goes
 * away as soon as the value is right (P7.2, P7.3).
 */
@Directive()
export abstract class FieldBase {
  private readonly submission = inject(SubmitFieldDirective, { optional: true, self: true });

  constructor() {
    if (this.submission) {
      this.submission.framed = true;
    }
  }

  readonly label = input.required<string>();

  /** The label is only read out, for example where a table header already says it. */
  readonly hideLabel = input(false, { transform: booleanAttribute });

  readonly hint = input('');

  readonly optional = input(false, { transform: booleanAttribute });

  /** Why the field can't be used now. The text takes the place of the hint. */
  readonly unavailable = input<string | null>(null);

  /** A mistake that doesn't come from the form's own rules. It shows at once. */
  readonly mistake = input<string | null>(null);

  // Set by `[formField]`.
  readonly errors = input<readonly ValidationError.WithOptionalFieldTree[]>([]);

  readonly disabled = input(false);

  readonly disabledReasons = input<readonly WithOptionalFieldTree<DisabledReason>[]>([]);

  readonly touch = output<void>();

  readonly id = nextId('field');

  protected readonly textId = `${this.id}-text`;

  private readonly form = inject(FORM_CHECKS, { optional: true });

  private readonly timesLeft = signal(0);

  protected readonly attempts = computed(() => this.form?.attempts() ?? 0);

  private readonly checkedError = linkedSignal<
    { message: string | null; checks: number },
    string | null
  >({
    source: () => ({
      message: (this.typedErrors()[0] ?? this.errors()[0])?.message ?? null,
      checks: this.attempts() + this.timesLeft(),
    }),
    computation: ({ message, checks }, previous) => {
      const wasChecked = previous !== undefined && previous.source.checks !== checks;
      const isShown = wasChecked || !!previous?.value;

      return isShown ? message : null;
    },
  });

  /** The text of the mistake to show now. */
  protected readonly shownError = computed(
    () => this.submission?.message() ?? this.mistake() ?? this.checkedError(),
  );

  protected readonly unavailableReason = computed(
    () => this.unavailable() ?? this.disabledReasons()[0]?.message ?? null,
  );

  protected readonly isUnavailable = computed(
    () => this.disabled() || this.unavailableReason() !== null,
  );

  protected readonly isLocked = computed(() => this.isUnavailable() || !!this.form?.locked());

  /** A hint or unit stays available while a mistake is shown. */
  protected readonly text = computed(() => this.unavailableReason() ?? this.hint());

  protected readonly describedBy = computed(() =>
    this.shownError() || this.text() ? this.textId : null,
  );

  protected readonly boxClass = computed(() => {
    if (this.isLocked()) {
      return LOCKED_CLASSES;
    }

    return this.shownError() ? 'err border-bad' : '';
  });

  /**
   * Mistakes in what was typed. A form gets them too, as `errors`; a field on its own only has
   * these.
   */
  protected typedErrors(): readonly ValidationError[] {
    return [];
  }

  /** Call when the focus leaves the field. */
  protected leave(): void {
    this.timesLeft.update((count) => count + 1);
    this.touch.emit();
  }
}
