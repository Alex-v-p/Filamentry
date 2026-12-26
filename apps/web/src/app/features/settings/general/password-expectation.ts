import { Injectable, computed, effect, inject, signal, untracked } from '@angular/core';

import { SignInAgain } from '../../../core/auth/sign-in-again';
import { PendingSaves } from '../../../core/saves/pending-saves';

export const PASSWORD_FORM_ID = 'settings-password';

/**
 * From sending a new password until its result is known, "Sign in again" says that the password may
 * have been changed (docs/design/D9.md, "No answer while changing the password"). The dialog can be
 * closed before that, so this lives outside it. Only in memory.
 */
@Injectable({ providedIn: 'root' })
export class PasswordExpectation {
  private readonly signInAgain = inject(SignInAgain);

  private readonly pending = inject(PendingSaves);

  private release: (() => void) | null = null;

  private readonly hasNoDialog = signal(false);

  /** Refused or never arrived; or nothing is open any more: saved, or discarded by signing out. */
  private readonly hasEnded = computed(
    () =>
      this.pending.unsaved().some(({ id }) => id === PASSWORD_FORM_ID) || !this.pending.hasAny(),
  );

  constructor() {
    effect(() => {
      if (this.hasNoDialog() && this.hasEnded()) {
        untracked(() => this.end());
      }
    });
  }

  begin(): void {
    this.hasNoDialog.set(false);
    this.release ??= this.signInAgain.expectPasswordChange();
  }

  /** The dialog closed. What is still expected then lasts until the look-up knows the result. */
  goOnWithoutDialog(): void {
    this.hasNoDialog.set(this.release !== null);
  }

  end(): void {
    this.hasNoDialog.set(false);
    this.release?.();
    this.release = null;
  }
}
