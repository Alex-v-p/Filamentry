import { Injectable, Injector, effect, inject, signal, untracked } from '@angular/core';

import { randomId } from '../api/random-id';
import { SessionStore } from '../auth/session-store';
import type { KeptSave } from './kept-save';

/** Everything typed that a tab keeps starts with one of these. */
export type KeptKind = 'filamentry.draft.' | 'filamentry.unsettled.';

const KINDS: readonly KeptKind[] = ['filamentry.draft.', 'filamentry.unsettled.'];

/** Shared by all tabs; says nothing but that somebody signed out since. */
const SIGN_OUT_MARK = 'filamentry.last-sign-out';

interface Stamped {
  /** The last sign-out before it was kept. */
  mark: string;
  value: unknown;
}

/**
 * What a tab keeps of typed values over a reload. The browser can also bring a tab back or copy it,
 * with all of this, long after the owner signed out in another tab. So everything carries the mark
 * of the last sign-out, and with another mark it is removed instead of read.
 */
@Injectable({ providedIn: 'root' })
export class TabStorage {
  private readonly injector = inject(Injector);

  /** Null: without the mark nobody could tell that somebody signed out, so nothing is kept. */
  private mark = readMark();

  private followsSession = false;

  private unclaimed: KeptSave[];

  private readonly timesSignedOutElsewhere = signal(0);

  /** Rises at the first sign-in after somebody signed out in another tab. */
  readonly signedOutElsewhere = this.timesSignedOutElsewhere.asReadonly();

  constructor() {
    this.removeOld();
    this.unclaimed = this.readAll('filamentry.unsettled.');
  }

  keep(kind: KeptKind, id: string, value: unknown): void {
    if (this.mark === null) {
      return;
    }

    try {
      const stamped: Stamped = { mark: this.mark, value };

      sessionStorage.setItem(kind + id, JSON.stringify(stamped));
    } catch {
      // Storage can be blocked or full. The page itself still holds everything.
    }
  }

  read<Value>(kind: KeptKind, id: string): Value | null {
    return this.readItem(kind + id) as Value | null;
  }

  private readAll<Value>(kind: KeptKind): Value[] {
    return keptKeys(kind)
      .map((key) => this.readItem(key) as Value | null)
      .filter((value) => value !== null);
  }

  /**
   * The saves from before the page was loaded, for the first one who asks: the `PendingSaves` of the
   * app. Another one, such as that of an example, has nothing to do with them.
   */
  claimUnsettled(): KeptSave[] {
    const kept = this.unclaimed;

    this.unclaimed = [];

    return kept;
  }

  forget(kind: KeptKind, id: string): void {
    remove(kind + id);
  }

  forgetAll(kind: KeptKind): void {
    keptKeys(kind).forEach(remove);
  }

  /** The owner signs out here: nothing stays, and the copies in other tabs don't count any more. */
  signOut(): void {
    this.mark = writeMark();
    KINDS.forEach((kind) => this.forgetAll(kind));
  }

  /**
   * Notices sign-outs in other tabs from now on. Until the next sign-in the old mark is used: what
   * this tab keeps after a sign-out elsewhere, before it heard of it, is from before that.
   */
  followSession(): void {
    if (this.followsSession) {
      return;
    }

    this.followsSession = true;

    const { state } = this.injector.get(SessionStore);

    if (untracked(state) === 'signed_in') {
      this.mark = readMark();
    }

    effect(
      () => {
        if (state() === 'signed_in') {
          untracked(() => this.compareMarks());
        }
      },
      { injector: this.injector },
    );
  }

  private compareMarks(): void {
    const mark = readMark();

    if (mark !== this.mark) {
      this.mark = mark;
      this.removeOld();
      this.timesSignedOutElsewhere.update((count) => count + 1);
    }
  }

  private removeOld(): void {
    KINDS.flatMap(keptKeys)
      .filter((key) => this.readItem(key) === null)
      .forEach(remove);
  }

  /** Null as well when it is from before the last sign-out, or can't be read. */
  private readItem(key: string): unknown {
    try {
      const stamped = JSON.parse(sessionStorage.getItem(key) ?? 'null') as Stamped | null;

      return stamped && this.mark !== null && stamped.mark === this.mark ? stamped.value : null;
    } catch {
      return null;
    }
  }
}

function keptKeys(kind: KeptKind): string[] {
  try {
    return Object.keys(sessionStorage).filter((key) => key.startsWith(kind));
  } catch {
    return [];
  }
}

function remove(key: string): void {
  try {
    sessionStorage.removeItem(key);
  } catch {
    // Nothing was stored either.
  }
}

function readMark(): string | null {
  try {
    return localStorage.getItem(SIGN_OUT_MARK) ?? 'none';
  } catch {
    return null;
  }
}

function writeMark(): string | null {
  try {
    const mark = randomId();

    localStorage.setItem(SIGN_OUT_MARK, mark);

    return mark;
  } catch {
    return null;
  }
}
