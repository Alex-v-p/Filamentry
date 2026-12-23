import { Injectable, computed, inject } from '@angular/core';

import { UnsavedChanges } from '../../shared/ui/surface';
import { Toasts } from '../../shared/ui/toast';
import { SessionStore } from '../auth/session-store';

/** "Sign out". Leaving the signed-in pages happens by itself once the session has ended. */
@Injectable({ providedIn: 'root' })
export class SignOut {
  private readonly session = inject(SessionStore);

  private readonly toasts = inject(Toasts);

  private readonly unsaved = inject(UnsavedChanges);

  /** With sign-in turned off there is nothing to sign out of. */
  readonly isOffered = computed(() => this.session.session()?.auth_enabled !== false);

  /** A page with unsaved changes asks first (board P19). */
  async run(): Promise<void> {
    if (!(await this.unsaved.confirmLeaving())) {
      return;
    }

    try {
      await this.session.signOut();
    } catch {
      this.toasts.error('Couldn’t sign out. You’re still signed in.', {
        action: { label: 'Try again', run: () => void this.run() },
      });
    }
  }
}
