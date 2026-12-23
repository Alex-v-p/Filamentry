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
import { Toasts } from '../../shared/ui/toast';
import { UnsavedChanges } from '../../shared/ui/surface/leave-page';
import type { SurfaceRef } from '../../shared/ui/surface/surface-types';
import { Surfaces } from '../../shared/ui/surface/surfaces';
import { UnsavedWorks, sentenceOf } from '../../shared/ui/surface/unsaved-works';
import { PageHold } from './page-hold';
import { SIGN_IN_PATH } from './return-url';
import { SessionStore } from './session-store';
import type { SignInAgainData, SignInAgainDialog } from './sign-in-again-dialog';

/** Loads the dialog, which isn't part of the first download. */
export const SIGN_IN_DIALOG_CODE = new InjectionToken('SIGN_IN_DIALOG_CODE', {
  providedIn: 'root',
  factory: () => () => import('./sign-in-again-dialog'),
});

/** `TabStorage` keeps it under this name, in local storage. */
const SIGN_OUT_MARK = 'filamentry.last-sign-out';

const NO_DIALOG =
  'Couldn’t open “Sign in again”. What you typed is still here. Sign in in another tab, or try again.';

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

  private readonly toasts = inject(Toasts);

  private readonly loadDialog = inject(SIGN_IN_DIALOG_CODE);

  /** Fetched at the start, so that it is there when a session ends. */
  private dialogCode = this.fetchDialog();

  private closeFailure: (() => void) | null = null;

  constructor() {
    this.hold.keepWhen(() => this.hasSomethingToKeep());

    effect(() => {
      const isHeld = this.hold.isHeld();

      untracked(() => (isHeld ? void this.open() : this.close()));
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

  private fetchDialog() {
    // A failure is dealt with when the dialog is needed.
    return this.loadDialog().catch(() => null);
  }

  private async open(): Promise<void> {
    let code = await this.dialogCode;

    if (!code) {
      this.dialogCode = this.fetchDialog();
      code = await this.dialogCode;
    }

    // Signed in again, or let go, while the code was on its way.
    if (!this.hold.isHeld() || this.dialog) {
      return;
    }

    if (!code) {
      this.sayThatTheDialogFailed();
      return;
    }

    const changed = this.works.changed();
    const dialogComponent = code.SignInAgainDialog;

    this.dialog = this.surfaces.open<SignInAgainDialog, SignInAgainData>(dialogComponent, {
      kind: 'dialog',
      title: 'Sign in again',
      data: { kept: keptSentence(sentenceOf(changed)) },
      // The focus goes back to the field, not to the Save button that found the session ended.
      origin: changed.at(-1)?.lastField() ?? undefined,
      keepsBelow: true,
      ignoreOutsideClick: true,
      // Only its two buttons close it.
      canClose: () => false,
    });
  }

  /** The page stays held and usable: a sign-in in another tab lets it go on. */
  private sayThatTheDialogFailed(): void {
    const toast = this.toasts.noAnswer(NO_DIALOG, {
      action: { label: 'Try again', run: () => this.open() },
    });

    this.closeFailure = () => this.toasts.close(toast);
  }

  private close(): void {
    this.closeFailure?.();
    this.closeFailure = null;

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
