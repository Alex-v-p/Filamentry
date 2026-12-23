import { Injectable, effect, inject } from '@angular/core';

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
