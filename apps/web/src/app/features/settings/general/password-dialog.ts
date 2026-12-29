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
import { Router } from '@angular/router';
import { of, tap, throwError } from 'rxjs';

import { ApiProblem } from '../../../core/api/problem';
import { PasswordField } from '../../../core/auth/password-field';
import { areSamePassword, newPasswordMistake } from '../../../core/auth/password-rules';
import { SessionStore } from '../../../core/auth/session-store';
import type { PasswordChanged } from '../../../core/auth/session-store';
import { createWaitCountdown, inSeconds, waitSecondsOf } from '../../../core/auth/wait-countdown';
import { NEVER_ARRIVED } from '../../../core/saves/save-rules';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import {
  EditFormDirective,
  FieldDescriptions,
  FieldRefusals,
  SaveProblem,
  SubmitFieldDirective,
  SubmitSummary,
  createEditForm,
} from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { openOnPage } from '../open-again';
import { PASSWORD_FORM_ID, PasswordExpectation } from './password-expectation';

export interface PasswordModel {
  current: string;
  next: string;
  again: string;
}

const ADDRESS = '/settings/general#password';

const WRONG_PASSWORD = 'wrong_password';

const WRONG_PASSWORD_TEXT = 'That isn’t your password now.';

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
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  templateUrl: './password-dialog.html',
})
export class PasswordDialog {
  private readonly session = inject(SessionStore);

  private readonly expectation = inject(PasswordExpectation);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly connection = inject(Connection);

  protected readonly surface = injectSurface();

  protected readonly inSeconds = inSeconds;

  private readonly fieldViews = viewChildren(PasswordField);

  protected readonly wait = createWaitCountdown();

  /** The save got no answer, so its result comes later and what was typed goes then. */
  private wasUnanswered = false;

  /** Why a save without an answer turned out not to be stored. The form itself is empty by then. */
  private readonly lateProblem = signal<ApiProblem | null>(null);

  protected readonly editForm = createEditForm<PasswordModel, PasswordChanged | null>({
    id: PASSWORD_FORM_ID,
    fields: FIELDS,
    record: { values: EMPTY, version: null },
    rules,
    keepsNothing: true,
    send: ({ values, idempotencyKey }) => {
      if (this.wait.isWaiting()) {
        return throwError(
          () =>
            new ApiProblem({
              kind: 'problem',
              status: 429,
              code: 'too_many_attempts',
              detail: 'Wait for the countdown, then try again.',
            }),
        );
      }

      if (this.connection.isOffline()) {
        return throwError(
          () =>
            new ApiProblem({
              kind: 'problem',
              status: 409,
              code: 'offline',
              detail: 'No connection. Reconnect and try again.',
            }),
        );
      }

      this.expectation.begin();
      this.lateProblem.set(null);

      return this.session
        .changePassword(values.current, values.next, idempotencyKey)
        .pipe(tap({ error: (error: unknown) => this.waitIfAsked(ApiProblem.from(error)) }));
    },
    // The look-up only knows that it was changed, not how many devices were signed out.
    readStored: () => of(null),
    explain: (problem) => this.explain(problem),
    onSaved: (changed) => this.done(changed),
    whenClosed: {
      name: () => 'Your password',
      about: 'Password',
      address: ADDRESS,
      reopen: () => void openOnPage(this.router, ADDRESS, () => openPasswordDialog(this.surfaces)),
      saved: (changed) => this.done(changed),
    },
  });

  /** The late reason, above the fields (F23.27); a wrong password is said at its field. */
  protected readonly lateNote = computed(() => {
    const problem = this.lateProblem();

    if (!problem || problem.code === WRONG_PASSWORD) {
      return null;
    }

    return problem.code === NEVER_ARRIVED ? 'Something went wrong. Try again.' : problem.detail;
  });

  protected readonly lateMistake = computed(() => {
    const isWrong = this.lateProblem()?.code === WRONG_PASSWORD;

    return isWrong && this.editForm.values().current === '' ? WRONG_PASSWORD_TEXT : null;
  });

  protected readonly unsaved = computed(() =>
    this.editForm.changed() && !this.editForm.noAnswer()
      ? 'Your password isn’t changed yet, so your old one still counts.'
      : null,
  );

  constructor() {
    // Opened again: the result may have come while the dialog was closed.
    this.wasUnanswered = untracked(
      () => this.editForm.noAnswer() || this.editForm.problem() !== null,
    );

    // Typed passwords are never kept when the session ends.
    effect(() => {
      if (this.session.state() === 'signed_out') {
        untracked(() => this.empty());
      }
    });

    effect(() => {
      if (this.editForm.noAnswer()) {
        this.wasUnanswered = true;
      } else if (!this.editForm.saving()) {
        untracked(() => this.resultIsKnown());
      }
    });

    inject(DestroyRef).onDestroy(() => this.expectation.goOnWithoutDialog());
  }

  /** Nothing is open: a result came, or nothing was sent yet. */
  private resultIsKnown(): void {
    this.expectation.end();

    const problem = this.editForm.problem();

    if (this.wasUnanswered && problem) {
      this.lateProblem.set(problem);
      this.empty();
      // Starts anew, so that the empty form closes without a question.
      this.editForm.discard();
    }

    this.wasUnanswered = false;
  }

  private empty(): void {
    this.fieldViews().forEach((field) => field.value.set(''));
    this.editForm.fields().value.set(EMPTY);
  }

  private waitIfAsked(problem: ApiProblem): void {
    const seconds = waitSecondsOf(problem);

    if (seconds !== null) {
      this.wait.start(seconds);
    }
  }

  private explain(problem: ApiProblem): FieldRefusals<PasswordModel> | null {
    // A late one belongs to a password that is about to go from the field: see `lateMistake`.
    return problem.code === WRONG_PASSWORD && !this.wasUnanswered
      ? { current: { message: WRONG_PASSWORD_TEXT } }
      : null;
  }

  private done(changed: PasswordChanged | null): void {
    this.expectation.end();
    this.empty();
    this.surface.close();
    this.toasts.success(changedText(changed?.sessions_ended));
  }
}

export function openPasswordDialog(surfaces: Surfaces, origin?: HTMLElement): void {
  surfaces.open(PasswordDialog, { kind: 'dialog', title: 'Change your password', origin });
}
