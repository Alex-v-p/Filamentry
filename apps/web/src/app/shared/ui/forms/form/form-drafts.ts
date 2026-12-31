import { Injectable, effect, inject, untracked } from '@angular/core';

import { PageHold } from '../../../../core/auth/page-hold';
import { SessionStore } from '../../../../core/auth/session-store';
import { TabStorage } from '../../../../core/saves/tab-storage';
import { FormDraft } from './kept-values';

const KIND = 'filamentry.draft.';

/** Long enough to come back to the page and open its form again. */
const FORGET_AFTER_MS = 60_000;

/**
 * Values that were typed and never sent, kept in this browser tab only while a sign-in is needed. A
 * form takes its draft back when it opens again; what nobody took is removed soon after signing in.
 * A save that isn't settled is kept by `PendingSaves` instead, for as long as that takes.
 */
@Injectable({ providedIn: 'root' })
export class FormDrafts {
  private readonly session = inject(SessionStore);

  private readonly storage = inject(TabStorage);

  private readonly hold = inject(PageHold);

  constructor() {
    this.storage.followSession();

    effect((onCleanup) => {
      if (!this.isSignedIn()) {
        return;
      }

      const timer = setTimeout(() => this.storage.forgetAll(KIND), FORGET_AFTER_MS);

      onCleanup(() => clearTimeout(timer));
    });
  }

  isSignedIn(): boolean {
    return this.session.state() === 'signed_in';
  }

  needsSignIn(): boolean {
    return this.session.state() === 'signed_out';
  }

  /**
   * For one form, in an injection context. The returned check is true when what was just forgotten
   * is only the sign-out, made in another tab, that ended the session of this held page. The copies
   * in the browser are dropped then, but the form stays as it was (docs/design/D9.md, "Session
   * ended"). It is true once at most: what is forgotten later is dropped from the form too.
   */
  followHeldPage(): () => boolean {
    let signOutsWhenHeld: number | null = null;

    effect(() => {
      const isHeld = this.hold.isHeld();

      untracked(() => {
        if (isHeld) {
          signOutsWhenHeld = this.storage.signedOutElsewhere();
          return;
        }

        if (this.isSignedIn()) {
          this.storage.compareMarks();

          // Nobody signed out elsewhere: there is nothing to make an exception for.
          if (this.storage.signedOutElsewhere() !== signOutsWhenHeld) {
            return;
          }
        }

        signOutsWhenHeld = null;
      });
    });

    return () => {
      const isHeldSignOut =
        signOutsWhenHeld !== null &&
        untracked(this.storage.signedOutElsewhere) === signOutsWhenHeld + 1;

      signOutsWhenHeld = null;

      return isHeldSignOut;
    };
  }

  keep<Model>(id: string, draft: FormDraft<Model>): void {
    this.storage.keep(KIND, id, draft);
  }

  /** Reads and removes it. Nothing typed shows before the owner is signed in. */
  take<Model>(
    id: string,
    fits: (draft: unknown) => draft is FormDraft<Model>,
  ): FormDraft<Model> | null {
    if (!this.isSignedIn()) {
      return null;
    }

    const draft = this.storage.read(KIND, id);

    this.forget(id);

    return fits(draft) ? draft : null;
  }

  forget(id: string): void {
    this.storage.forget(KIND, id);
  }
}
