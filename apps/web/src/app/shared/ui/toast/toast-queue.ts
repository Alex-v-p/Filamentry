import { LiveAnnouncer } from '@angular/cdk/a11y';
import { DOCUMENT, DestroyRef, Injectable, effect, inject, signal, untracked } from '@angular/core';

import { PageHold } from '../../../core/auth/page-hold';
import { SessionStore } from '../../../core/auth/session-store';
import { Toast } from './toast-types';

const STAYS_MS = 5_000;

const STAYS_WITH_ACTION_MS = 10_000;

const WAITS_AT_MOST_MS = 60_000;

interface WaitingToast {
  toast: Toast;
  sinceMs: number;
}

/**
 * Which toast is in view and for how long (docs/design/D0.md, "Messages"). One at a time: a new one
 * replaces the old, but a success waits until an error or "No answer" is closed. What isn't saved
 * steps aside for all of them and then comes back.
 */
@Injectable({ providedIn: 'root' })
export class ToastQueue {
  private readonly shown = signal<Toast | null>(null);

  readonly current = this.shown.asReadonly();

  private readonly announcer = inject(LiveAnnouncer);

  private readonly document = inject(DOCUMENT);

  private readonly session = inject(SessionStore);

  private readonly pageHold = inject(PageHold);

  /** The newest success that came while an error or "No answer" was in view. */
  private waiting: WaitingToast | null = null;

  /** Typed values that aren't saved. */
  private lasting: Toast | null = null;

  /** Coming back into view is no news. */
  private readonly announced = new WeakSet<Toast>();

  private timer: ReturnType<typeof setTimeout> | undefined;

  private remainingMs = 0;

  private runsSince: number | null = null;

  private isHeld = false;

  constructor() {
    const followVisibility = () => this.updateTimer();

    this.document.addEventListener('visibilitychange', followVisibility);
    this.forgetWhenSignedOut();

    inject(DestroyRef).onDestroy(() => {
      this.document.removeEventListener('visibilitychange', followVisibility);
      this.stopTimer();
    });
  }

  /** `inPlaceOf` is the toast it is the result of. */
  add(toast: Toast, inPlaceOf: number | null = null): void {
    const current = this.shown();
    const tone = current?.tone;

    if (current && current.id === inPlaceOf) {
      this.show(toast);
      return;
    }

    if (toast.tone === 'success' && (tone === 'error' || tone === 'no-answer')) {
      this.waiting = { toast, sinceMs: Date.now() };
      return;
    }

    this.show(toast);
  }

  /** Shown whenever there is nothing else, until it is taken away with null. */
  setLasting(toast: Toast | null): void {
    const current = this.shown();

    this.lasting = toast;

    if (current === null || current.tone === 'unsaved') {
      this.showNext();
    }
  }

  close(toast?: Pick<Toast, 'id'>): void {
    const current = this.shown();

    if (current && (!toast || toast.id === current.id)) {
      this.showNext();
    }
  }

  /** Closes the error about this subject, so that a message waiting behind it shows. */
  closeError(subject: string): void {
    const current = this.shown();

    if (current?.tone === 'error' && current.subject === subject) {
      this.showNext();
    }
  }

  /** The time stands still while the pointer or the focus is on the toast. */
  hold(isHeld: boolean): void {
    this.isHeld = isHeld;
    this.updateTimer();
  }

  /**
   * Toasts name typed things, and after a sign-out nothing of those may show or be read out
   * (docs/design/D0.md, criterion 50). The session state follows a sign-out in another tab too.
   */
  private forgetWhenSignedOut(): void {
    effect(() => {
      const state = this.session.state();
      // A held page keeps its toasts for the sign-in over it. "Leave without saving" releases it.
      const isHeld = this.pageHold.isHeld();

      if (state !== 'signed_out' && state !== 'setup_required') {
        return;
      }

      untracked(() => {
        if (!isHeld) {
          this.waiting = null;
          this.close();
        }

        // An empty announcement, not `clear()`: that leaves one on its way, which is written later.
        void this.announcer.announce('');
      });
    });
  }

  private showNext(): void {
    const waiting = this.waiting;
    const isRecent = !!waiting && Date.now() - waiting.sinceMs <= WAITS_AT_MOST_MS;
    const next = isRecent ? waiting.toast : this.lasting;

    this.stopTimer();
    this.waiting = null;

    if (next) {
      this.show(next);
    } else {
      this.shown.set(null);
    }
  }

  private show(toast: Toast): void {
    this.stopTimer();
    this.shown.set(toast);
    this.remainingMs = toast.action ? STAYS_WITH_ACTION_MS : STAYS_MS;
    this.updateTimer();

    if (this.announced.has(toast)) {
      return;
    }

    this.announced.add(toast);

    // Announced here and not by the toast itself: a live region that has just been added is often
    // not read out.
    void this.announcer.announce(
      toast.action ? `${toast.text} ${toast.action.label}` : toast.text,
      toast.tone === 'success' ? 'polite' : 'assertive',
    );
  }

  private updateTimer(): void {
    const toast = this.shown();
    const mayRun = toast?.tone === 'success' && !this.isHeld && !this.document.hidden;

    if (!mayRun) {
      this.stopTimer();
      return;
    }

    if (this.runsSince === null) {
      this.runsSince = Date.now();
      this.timer = setTimeout(() => this.close(toast), this.remainingMs);
    }
  }

  private stopTimer(): void {
    clearTimeout(this.timer);

    if (this.runsSince !== null) {
      this.remainingMs -= Date.now() - this.runsSince;
      this.runsSince = null;
    }
  }
}
