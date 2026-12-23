import {
  Injectable,
  InjectionToken,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { Router } from '@angular/router';

import { PendingSaves } from '../saves/pending-saves';
import { TabStorage } from '../saves/tab-storage';
import { SessionCache } from '../data/session-cache';
import { UnsavedChanges } from '../../shared/ui/surface/leave-page';
import type { SurfaceRef } from '../../shared/ui/surface/surface-types';
import { Surfaces } from '../../shared/ui/surface/surfaces';
import { UnsavedWorks, sentenceOf } from '../../shared/ui/surface/unsaved-works';
import { PageHold } from './page-hold';
import { SIGN_IN_PATH } from './return-url';
import { SessionStore } from './session-store';
import { SignInAgainData, SignInAgainDialog } from './sign-in-again-dialog';
import { ShownMessage, SignInBlocked } from './sign-in-blocked';

/**
 * The dialog's code comes with the app's own, so that nothing has to be fetched when a session ends:
 * a browser can remember a failed `import()` and fail every later try. Only a spec replaces this.
 */
export const SIGN_IN_DIALOG_CODE = new InjectionToken('SIGN_IN_DIALOG_CODE', {
  providedIn: 'root',
  factory: () => () => Promise.resolve({ SignInAgainDialog }),
});

/** `TabStorage` keeps it under this name, in local storage. */
const SIGN_OUT_MARK = 'filamentry.last-sign-out';

function noDialogText(mayHaveChangedPassword: boolean): string {
  // The fields of a password change are emptied, so nothing typed is left to speak of.
  const about = mayHaveChangedPassword
    ? 'Your password may have been changed just now.'
    : 'What you typed is still here.';

  return `Your session ended, but “Sign in again” couldn’t open. ${about} Try again, or use another tab to sign in.`;
}

/**
 * "Sign in again" (docs/design/D9.md, F19 and F39). When a session ends while something is typed,
 * the page stays as it is and the dialog opens over it; after signing in nothing is saved by itself.
 * With nothing typed the sign-in page takes over, see `redirectWhenSessionEnds`.
 */
@Injectable({ providedIn: 'root' })
export class SignInAgain {
  private readonly session = inject(SessionStore);

  private readonly hold = inject(PageHold);

  private readonly unsaved = inject(UnsavedChanges);

  private readonly works = inject(UnsavedWorks);

  private readonly pending = inject(PendingSaves);

  private readonly storage = inject(TabStorage);

  private readonly cache = inject(SessionCache);

  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  /** Only in memory: nothing about a password change is kept in the browser. */
  private readonly passwordChanges = signal(0);

  readonly mayHaveChangedPassword = computed(() => this.passwordChanges() > 0);

  private dialog: SurfaceRef<void> | null = null;

  private readonly blocked = inject(SignInBlocked);

  private readonly loadDialog = inject(SIGN_IN_DIALOG_CODE);

  private failure: ShownMessage | null = null;

  constructor() {
    this.hold.keepWhen(() => this.hasSomethingToKeep());

    effect(() => {
      const isHeld = this.hold.isHeld();

      untracked(() => (isHeld ? void this.open() : this.close()));
    });

    effect(() => {
      // A Save that was not sent shows again why.
      if (this.hold.refusedSaves() > 0) {
        untracked(() => this.failure?.repeat());
      }
    });
  }

  /**
   * For the form that changes the password, from sending it until its result is known: a session
   * that ends meanwhile may have ended by that change. Returns what to call once the result is known.
   */
  expectPasswordChange(): () => void {
    let isExpected = true;

    this.passwordChanges.update((count) => count + 1);

    return () => {
      if (isExpected) {
        isExpected = false;
        this.passwordChanges.update((count) => count - 1);
      }
    };
  }

  /** "Leave without saving", and setup being needed again: what was typed is dropped. */
  async leave(path: string = SIGN_IN_PATH): Promise<void> {
    this.hold.release();
    this.session.forgetEnding();

    this.unsaved.discardAll();
    this.pending.discardUnsaved(this.pending.unsaved());

    // A save that is still being looked up holds typed values too.
    if (this.pending.hasAny()) {
      keepingSignOutMark(() => this.pending.discardAll());
    }

    this.storage.forgetAll('filamentry.draft.');
    this.cache.clear();

    await this.router.navigateByUrl(path);
  }

  private hasSomethingToKeep(): boolean {
    return (
      this.mayHaveChangedPassword() ||
      this.unsaved.sentence() !== null ||
      // Its form locks the fields and says nothing about unsaved values until it knows.
      this.pending.waiting() > 0
    );
  }

  private async open(): Promise<void> {
    const load = () => this.loadDialog().catch(() => null);
    const code = (await load()) ?? (await load());

    // Signed in again, or let go, while the code was on its way.
    if (!this.hold.isHeld() || this.dialog) {
      return;
    }

    if (!code) {
      this.failure ??= this.blocked.show(
        noDialogText(this.mayHaveChangedPassword()),
        () => void this.open(),
      );
      return;
    }

    this.closeFailure();

    const changed = this.works.changed();
    const dialogComponent = code.SignInAgainDialog;

    this.dialog = this.surfaces.open<SignInAgainDialog, SignInAgainData>(dialogComponent, {
      kind: 'dialog',
      title: 'Sign in again',
      data: { kept: keptSentence(sentenceOf(changed)), signInAgain: this },
      // The focus goes back to the field, not to the Save button that found the session ended.
      origin: changed.at(-1)?.lastField() ?? undefined,
      keepsBelow: true,
      ignoreOutsideClick: true,
      // Only its two buttons close it.
      canClose: () => false,
    });
  }

  private closeFailure(): void {
    this.failure?.close();
    this.failure = null;
  }

  private close(): void {
    this.closeFailure();

    this.dialog?.close();
    this.dialog = null;
  }
}

/**
 * Stopgap: `PendingSaves.discardAll` also writes the sign-out mark that all tabs share, and "Leave
 * without saving" signs nobody out. Without the old mark other tabs would drop what they keep.
 */
function keepingSignOutMark(discard: () => void): void {
  const mark = localStorage.getItem(SIGN_OUT_MARK);

  discard();

  if (mark === null) {
    localStorage.removeItem(SIGN_OUT_MARK);
  } else {
    localStorage.setItem(SIGN_OUT_MARK, mark);
  }
}

function keptSentence(changes: string | null): string {
  return changes?.startsWith('You changed the weight')
    ? 'The weight you typed is kept.'
    : 'What you typed on this page is kept.';
}
