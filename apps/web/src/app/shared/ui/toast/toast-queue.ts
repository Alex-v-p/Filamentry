import { LiveAnnouncer } from '@angular/cdk/a11y';
import { DOCUMENT, DestroyRef, Injectable, inject, signal } from '@angular/core';

import { Toast } from './toast-types';

const STAYS_MS = 5_000;

const STAYS_WITH_ACTION_MS = 10_000;

/**
 * Which toast is in view and for how long (docs/design/D0.md, "Messages"). One at a time: a new one
 * replaces the old, but a success waits until an error is closed.
 */
@Injectable({ providedIn: 'root' })
export class ToastQueue {
  private readonly shown = signal<Toast | null>(null);

  readonly current = this.shown.asReadonly();

  private readonly announcer = inject(LiveAnnouncer);

  private readonly document = inject(DOCUMENT);

  /** A success that came while an error was in view. */
  private waiting: Toast | null = null;

  private timer: ReturnType<typeof setTimeout> | undefined;

  private remainingMs = 0;

  private runsSince: number | null = null;

  private isHeld = false;

  constructor() {
    const followVisibility = () => this.updateTimer();

    this.document.addEventListener('visibilitychange', followVisibility);

    inject(DestroyRef).onDestroy(() => {
      this.document.removeEventListener('visibilitychange', followVisibility);
      this.stopTimer();
    });
  }

  add(toast: Toast): void {
    if (toast.tone === 'success' && this.shown()?.tone === 'error') {
      this.waiting = toast;
      return;
    }

    this.show(toast);
  }

  close(toast?: Toast): void {
    const current = this.shown();

    if (!current || (toast && toast.id !== current.id)) {
      return;
    }

    const next = this.waiting;

    this.stopTimer();
    this.waiting = null;
    this.shown.set(null);

    if (next) {
      this.show(next);
    }
  }

  /** The time stands still while the pointer or the focus is on the toast. */
  hold(isHeld: boolean): void {
    this.isHeld = isHeld;
    this.updateTimer();
  }

  private show(toast: Toast): void {
    this.stopTimer();
    this.shown.set(toast);
    this.remainingMs = toast.action ? STAYS_WITH_ACTION_MS : STAYS_MS;
    this.updateTimer();

    // Announced here and not by the toast itself: a live region that has just been added is often
    // not read out.
    void this.announcer.announce(
      toast.action ? `${toast.text} ${toast.action.label}` : toast.text,
      toast.tone === 'error' ? 'assertive' : 'polite',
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
