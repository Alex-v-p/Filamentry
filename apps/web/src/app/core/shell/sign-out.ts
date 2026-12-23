import { Injectable, computed, inject, signal } from '@angular/core';

import { SessionStore } from '../auth/session-store';

/** "Sign out". Leaving the signed-in pages happens by itself once the session has ended. */
@Injectable({ providedIn: 'root' })
export class SignOut {
  private readonly session = inject(SessionStore);

  private readonly didFail = signal(false);

  private confirmations: (() => Promise<boolean>)[] = [];

  /** With sign-in turned off there is nothing to sign out of. */
  readonly isOffered = computed(() => this.session.session()?.auth_enabled !== false);

  /** True after a sign-out that got no answer: you are still signed in. */
  readonly failed = this.didFail.asReadonly();

  /**
   * A page with unsaved changes asks first (board P19). Call the result when it no longer has
   * anything to ask.
   */
  askFirst(confirm: () => Promise<boolean>): () => void {
    this.confirmations.push(confirm);

    return () => {
      this.confirmations = this.confirmations.filter((entry) => entry !== confirm);
    };
  }

  async run(): Promise<void> {
    this.didFail.set(false);

    for (const confirm of this.confirmations) {
      if (!(await confirm())) {
        return;
      }
    }

    try {
      await this.session.signOut();
    } catch {
      this.didFail.set(true);
    }
  }

  dismiss(): void {
    this.didFail.set(false);
  }
}
