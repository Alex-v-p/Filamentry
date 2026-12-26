import {
  Component,
  DestroyRef,
  computed,
  effect,
  inject,
  signal,
  untracked,
  viewChildren,
} from '@angular/core';
import { FormField, SchemaPathTree, required, validate } from '@angular/forms/signals';
import { of, tap } from 'rxjs';

import { ApiProblem } from '../../../core/api/problem';
import { PasswordField } from '../../../core/auth/password-field';
import { areSamePassword, newPasswordMistake } from '../../../core/auth/password-rules';
import { SessionStore } from '../../../core/auth/session-store';
import type { PasswordChanged } from '../../../core/auth/session-store';
import { SignInAgain } from '../../../core/auth/sign-in-again';
import { createWaitCountdown, inSeconds, waitSecondsOf } from '../../../core/auth/wait-countdown';
import { NEVER_ARRIVED } from '../../../core/saves/save-rules';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import {
  EditFormDirective,
  FieldDescriptions,
  FieldRefusals,
  SaveProblem,
  createEditForm,
} from '../../../shared/ui/forms';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';

export interface PasswordModel {
  current: string;
  next: string;
  again: string;
}

const EMPTY: PasswordModel = { current: '', next: '', again: '' };

const FIELDS: FieldDescriptions<PasswordModel> = {
  current: { label: 'Password now', noun: 'your password', secret: true },
  next: { label: 'New password', noun: 'the new password', secret: true },
  again: { label: 'New password again', noun: 'the new password', secret: true },
};

/** "Password changed.", with the other devices counted when the server's answer told them. */
export function changedText(sessionsEnded: number | null | undefined): string {
  if (!sessionsEnded) {
    return 'Password changed.';
  }

  return sessionsEnded === 1
    ? 'Password changed. Your other device was signed out.'
    : `Password changed. Your ${sessionsEnded} other devices were signed out.`;
}

function rules(path: SchemaPathTree<PasswordModel>): void {
  required(path.current, { message: 'Type your password first.' });

  validate(path.next, ({ value }) => {
    const message = newPasswordMistake(value());

    return message ? { kind: 'password', message } : null;
  });

  validate(path.again, ({ value, valueOf }) =>
    areSamePassword(value(), valueOf(path.next))
      ? null
      : { kind: 'different', message: 'The two passwords are different. Type it again.' },
  );
}

/**
 * "Change your password" (F23.4 to F23.7, F23.25 and F23.27). Nothing typed here, no key and no
 * result stays in the browser.
 */
@Component({
  selector: 'app-password-dialog',
  imports: [
    Button,
    EditFormDirective,
    FormField,
    Note,
    PasswordField,
    SaveProblem,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  templateUrl: './password-dialog.html',
})
export class PasswordDialog {
  private readonly session = inject(SessionStore);

  private readonly signInAgain = inject(SignInAgain);

  private readonly toasts = inject(Toasts);

  protected readonly surface = injectSurface();

  protected readonly inSeconds = inSeconds;

  private readonly fieldViews = viewChildren(PasswordField);

  protected readonly wait = createWaitCountdown();

  /** A save of this dialog got no answer, so its result may come after signing in again. */
  private readonly wasUnanswered = signal(false);

  private expectation: (() => void) | null = null;

  protected readonly editForm = createEditForm<PasswordModel, PasswordChanged | null>({
    id: 'settings-password',
    fields: FIELDS,
    record: { values: EMPTY, version: null },
    rules,
    keepsNothing: true,
    send: ({ values, idempotencyKey }) => {
      this.expectation ??= this.signInAgain.expectPasswordChange();

      return this.session.changePassword(values.current, values.next, idempotencyKey).pipe(
        tap({
          next: () => this.resultIsKnown(),
          error: (error: unknown) => this.refused(ApiProblem.from(error)),
        }),
      );
    },
    // The look-up only knows that it was changed, not how many devices were signed out.
    readStored: () => {
      this.resultIsKnown();

      return of(null);
    },
    explain: (problem) => this.explain(problem),
    onSaved: (changed) => this.done(changed),
    whenClosed: {
      name: () => 'Your password',
      about: 'Password',
      address: '/settings/general#password',
      reopen: () => undefined,
      saved: (changed) => this.done(changed),
    },
  });

  /** F23.27: the look-up says that the change never arrived. */
  protected readonly neverArrived = computed(() => this.editForm.problem()?.code === NEVER_ARRIVED);

  protected readonly unsaved = computed(() =>
    this.editForm.changed() && !this.editForm.noAnswer()
      ? 'Your password isn’t changed yet, so your old one still counts.'
      : null,
  );

  constructor() {
    // The session ended, or the result of a lost try came: typed passwords are never kept.
    effect(() => {
      const isSignedOut = this.session.state() === 'signed_out';
      const hasLateProblem = this.wasUnanswered() && this.editForm.problem() !== null;

      if (isSignedOut || hasLateProblem) {
        untracked(() => this.empty());
      }

      if (hasLateProblem) {
        untracked(() => {
          this.wasUnanswered.set(false);
          this.resultIsKnown();
        });
      }
    });

    inject(DestroyRef).onDestroy(() => this.resultIsKnown());
  }

  private empty(): void {
    this.fieldViews().forEach((field) => field.value.set(''));
    this.editForm.fields().value.set(EMPTY);
  }

  private resultIsKnown(): void {
    this.expectation?.();
    this.expectation = null;
  }

  private refused(problem: ApiProblem): void {
    const seconds = waitSecondsOf(problem);

    if (seconds !== null) {
      this.wait.start(seconds);
    }

    // Without an answer the change may have happened, so the expectation stays.
    if (problem.kind === 'problem' && problem.status < 500) {
      this.resultIsKnown();
    } else {
      this.wasUnanswered.set(true);
    }
  }

  private explain(problem: ApiProblem): FieldRefusals<PasswordModel> | null {
    return problem.code === 'wrong_password'
      ? { current: { message: 'That isn’t your password now.' } }
      : null;
  }

  private done(changed: PasswordChanged | null): void {
    this.empty();
    this.surface.close();
    this.toasts.success(changedText(changed?.sessions_ended));
  }
}
