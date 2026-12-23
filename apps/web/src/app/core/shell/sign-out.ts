import { Injectable, computed, inject } from '@angular/core';

import { UnsavedChanges } from '../../shared/ui/surface';
import { Toasts } from '../../shared/ui/toast';
import { ApiProblem } from '../api/problem';
import { SessionStore } from '../auth/session-store';
import { PendingSaves } from '../saves/pending-saves';
import { SURFACE_OPENER } from './shell-sources';
import { askToSignOut } from './sign-out-question';

const REFUSED = 'Couldn’t sign out. You’re still signed in.';

const NO_ANSWER = 'No answer. You may still be signed in.';

/** "Sign out". Leaving the signed-in pages happens by itself once the session has ended. */
@Injectable({ providedIn: 'root' })
export class SignOut {
  private readonly session = inject(SessionStore);

  private readonly toasts = inject(Toasts);

  private readonly unsaved = inject(UnsavedChanges);

  private readonly pendingSaves = inject(PendingSaves);

  private readonly surfaces = inject(SURFACE_OPENER);

  /** With sign-in turned off there is nothing to sign out of. */
  readonly isOffered = computed(() => this.session.session()?.auth_enabled !== false);

  /** Asks first when something typed, being looked up or unsaved would be lost. */
  async run(): Promise<void> {
    const wouldLose = this.unsaved.sentence() !== null || this.pendingSaves.hasAny();

    if (wouldLose && !(await askToSignOut(this.surfaces))) {
      return;
    }

    try {
      await this.session.signOut();
    } catch (error) {
      this.report(ApiProblem.from(error));
      return;
    }

    this.pendingSaves.discardAll();
  }

  private report(problem: ApiProblem): void {
    // The session had already ended, which is what was asked for.
    if (problem.code === 'not_signed_in') {
      return;
    }

    // A server error may come after the session was ended, so it says no more than silence does.
    const isRefusal =
      problem.kind === 'problem' && problem.status !== 500 && problem.code !== 'internal_error';

    this.toasts.error(isRefusal ? REFUSED : NO_ANSWER, {
      action: { label: 'Try again', run: () => void this.run() },
    });
  }
}
