import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, computed, inject, signal, untracked } from '@angular/core';
import { Observable, defer, finalize, firstValueFrom, tap } from 'rxjs';

import { ApiClient } from '../api/api-client';
import { CsrfToken } from '../api/csrf-token';
import type { components } from '../api/generated/api';
import { ApiProblem } from '../api/problem';
import { SessionCache } from '../data/session-cache';
import { withAnswerLimit } from '../saves/answer-limit';
import { PageHold } from './page-hold';
import { normalisedPassword } from './password-rules';
import { TypingWatch, watchTyping } from './typing-watch';

/** What every sign-in endpoint answers. */
export type SessionInfo = components['schemas']['SessionState'];

export type SessionState = components['schemas']['SessionStatus'];

/** What a first setup begins with. */
export type StartWith = components['schemas']['StartWith'];

export type PasswordChanged = components['schemas']['PasswordChanged'];

/** How the last session of this tab ended. `ended`: not by the owner's doing here. */
export type SessionEnding = 'ended' | 'signed_out' | 'signed_out_everywhere';

export const SESSION_CHANNEL = 'filamentry-session';

/** How often the server is asked again while it doesn't answer (docs/design/D9.md, F3.10). */
const RETRY_MS = 10_000;

interface UnansweredSignOut {
  ending: SessionEnding;

  /** Since the sign-out was asked: what was typed after that is not the owner's to lose. */
  typing: TypingWatch;
}

/**
 * Who is signed in. Other tabs are only told that something changed; each one then asks the
 * server itself, so no token or state travels between tabs.
 */
@Injectable({ providedIn: 'root' })
export class SessionStore {
  private readonly api = inject(ApiClient);

  private readonly csrf = inject(CsrfToken);

  private readonly cache = inject(SessionCache);

  private readonly hold = inject(PageHold);

  private readonly document = inject(DOCUMENT);

  private readonly channel =
    typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel(SESSION_CHANNEL);

  /** Raised by every change, so that a slower, older answer cannot undo a newer one. */
  private revision = 0;

  private loading: Promise<void> | null = null;

  /** Sign-ins, sign-outs and password changes still under way. Their answers decide. */
  private changing = 0;

  private confirming = false;

  private retryTimer: ReturnType<typeof setTimeout> | undefined;

  /** A sign-out that got no answer. The next answer about the session shows whether it worked. */
  private unansweredSignOut: UnansweredSignOut | null = null;

  private afterUnansweredSignOut: () => void = () => undefined;

  private readonly info = signal<SessionInfo | null>(null);

  private readonly problem = signal<ApiProblem | null>(null);

  private readonly ending = signal<SessionEnding | null>(null);

  private readonly signInProblem = signal<ApiProblem | null>(null);

  readonly session = this.info.asReadonly();

  /** `unknown` until the server answered for the first time. */
  readonly state = computed<SessionState | 'unknown'>(() => this.info()?.state ?? 'unknown');

  readonly loadError = this.problem.asReadonly();

  /** Why a sign-in got no answer, until the server answers again. */
  readonly unansweredSignIn = this.signInProblem.asReadonly();

  /** Null while signed in, and when this tab never saw a session end. */
  readonly endedHow = this.ending.asReadonly();

  constructor() {
    if (this.channel) {
      this.channel.onmessage = () => void this.load();
    }

    inject(DestroyRef).onDestroy(() => {
      clearTimeout(this.retryTimer);
      this.unansweredSignOut?.typing.stop();
      this.channel?.close();
    });
  }

  /** Reads the session once; later calls return at once. */
  ensureLoaded(): Promise<void> {
    if (this.info()) {
      return Promise.resolve();
    }

    // A failed read is tried again, a running one is shared.
    return this.loading && !this.problem() ? this.loading : this.load();
  }

  /** A read of the session was started and no answer has come yet. */
  isUnanswered(): boolean {
    return this.loading !== null && untracked(this.info) === null;
  }

  load(): Promise<void> {
    const revision = ++this.revision;

    // A server that hangs would otherwise end the tries: the next one is planned after a failure.
    const read = withAnswerLimit(this.api.get('/api/v1/auth/session'));

    const loading: Promise<void> = firstValueFrom(read).then(
      (info) => {
        // While a change is under way, this answer may describe the session before it.
        if (this.changing > 0) {
          return undefined;
        }

        if (revision !== this.revision) {
          // A newer read or change replaced this one; wait for that instead.
          return this.loading === loading ? undefined : (this.loading ?? undefined);
        }

        return this.apply(info);
      },
      (error: unknown) => {
        if (revision === this.revision) {
          const problem = ApiProblem.from(error);

          this.problem.set(problem);

          if (this.signInProblem()) {
            this.signInProblem.set(problem);
          }

          this.retryWhileAway();
        }
      },
    );

    this.loading = loading;

    return loading;
  }

  /**
   * One key per set of values, kept by the caller: the same key never goes out with others. The
   * request is cancelled when the caller stops listening.
   */
  setup(
    setupToken: string,
    password: string,
    startWith: StartWith,
    idempotencyKey: string,
  ): Observable<SessionInfo> {
    const body = {
      setup_token: setupToken,
      password: normalisedPassword(password),
      start_with: startWith,
    };

    return this.changing$(this.api.post('/api/v1/auth/setup', { body, idempotencyKey }));
  }

  signIn(password: string): Promise<void> {
    const body = { password: normalisedPassword(password) };

    this.signInProblem.set(null);

    return this.change(withAnswerLimit(this.api.post('/api/v1/auth/sign-in', { body })));
  }

  /**
   * A sign-in got no answer. The session is read until the server answers, which also shows whether
   * the sign-in worked after all.
   */
  waitForServer(problem: ApiProblem): void {
    this.signInProblem.set(problem);
    this.retryWhileAway();
  }

  /** `discard` runs when a sign-out without an answer turns out to have worked. */
  whenUnansweredSignOutWorked(discard: () => void): void {
    this.afterUnansweredSignOut = discard;
  }

  signOut(): Promise<void> {
    return this.endOwnSession(this.api.post('/api/v1/auth/sign-out'), 'signed_out');
  }

  signOutEverywhere(): Promise<void> {
    const request = this.api.post('/api/v1/auth/sign-out-everywhere');

    return this.endOwnSession(request, 'signed_out_everywhere');
  }

  /** As `setup`: the key belongs to the form that asks. */
  changePassword(
    currentPassword: string,
    newPassword: string,
    idempotencyKey: string,
  ): Observable<PasswordChanged> {
    const body = {
      current_password: normalisedPassword(currentPassword),
      new_password: normalisedPassword(newPassword),
    };

    return this.changing$(this.api.post('/api/v1/auth/change-password', { body, idempotencyKey }));
  }

  /** The sign-in page then says nothing about it, after "Leave without saving". */
  forgetEnding(): void {
    this.ending.set(null);
  }

  /**
   * The API refused a request because there is no session. That request may belong to an earlier
   * session (before a password change, or a sign-out and sign-in), so the server is asked again.
   */
  expired(): void {
    const current = this.info();
    const isSignedOut = current !== null && current.state !== 'signed_in';

    if (isSignedOut || this.changing > 0 || this.confirming) {
      return;
    }

    // Many polls can be refused at once; one read answers them all.
    this.confirming = true;

    void this.load().then(() => {
      this.confirming = false;

      if (current && this.info()?.state !== 'signed_in') {
        this.channel?.postMessage('changed');
      }
    });
  }

  private async endOwnSession(
    request: Observable<SessionInfo>,
    ending: SessionEnding,
  ): Promise<void> {
    const typing = watchTyping(this.document);

    try {
      await this.change(request, ending);
      typing.stop();
    } catch (error) {
      if (isAnswerLost(ApiProblem.from(error))) {
        this.unansweredSignOut?.typing.stop();
        this.unansweredSignOut = { ending, typing };
        void this.load();
      } else {
        typing.stop();
      }

      throw error;
    }
  }

  private async change(request: Observable<SessionInfo>, ending?: SessionEnding): Promise<void> {
    await firstValueFrom(this.changing$(request, ending));
  }

  /** While it is under way, other answers about the session are ignored. */
  private changing$<Info extends SessionInfo>(
    request: Observable<Info>,
    ending?: SessionEnding,
  ): Observable<Info> {
    return defer(() => {
      let isOpen = true;
      const settle = () => {
        if (isOpen) {
          isOpen = false;
          this.changing--;
        }
      };

      this.changing++;

      return request.pipe(
        tap({
          next: (info) => {
            settle();
            this.revision++;
            this.apply(info, ending);
            this.channel?.postMessage('changed');
          },
          error: (error: unknown) => {
            settle();

            if (ApiProblem.from(error).code === 'not_signed_in') {
              this.expired();
            }
          },
        }),
        finalize(settle),
      );
    });
  }

  /**
   * Without a first answer there is no CSRF token and no guard decision, and a sign-in without an
   * answer may have worked, so ask again.
   */
  private retryWhileAway(): void {
    if (this.info() && !this.signInProblem() && !this.unansweredSignOut) {
      return;
    }

    clearTimeout(this.retryTimer);
    this.retryTimer = setTimeout(() => void this.load(), RETRY_MS);
  }

  private apply(info: SessionInfo, ending: SessionEnding = 'ended'): void {
    const previous = untracked(this.info)?.state;
    const asked = this.unansweredSignOut;

    this.unansweredSignOut = null;
    asked?.typing.stop();

    clearTimeout(this.retryTimer);
    this.csrf.value = info.csrf_token ?? null;
    this.problem.set(null);
    this.signInProblem.set(null);
    this.info.set(info);

    if (previous === 'signed_in' && info.state !== 'signed_in') {
      // Typed since the sign-out was asked: the page stays, as when a session ends by itself.
      const isKept = asked?.typing.hasTyped() && untracked(() => this.hold.holdIfNeeded());
      const signOut = isKept ? null : asked;

      this.endSession(signOut?.ending ?? ending);

      if (signOut) {
        this.afterUnansweredSignOut();
      }
    }

    if (info.state === 'signed_in') {
      this.ending.set(null);
    }

    if (previous !== undefined && previous !== 'signed_in' && info.state === 'signed_in') {
      this.hold.release();
      this.cache.restore();
    }
  }

  /** What was loaded stays while the page is held for a sign-in over it. */
  private endSession(ending: SessionEnding): void {
    this.ending.set(ending);

    if (ending !== 'ended') {
      this.hold.release();
    } else if (untracked(() => this.hold.holdIfNeeded())) {
      return;
    }

    this.cache.clear();
  }
}

/** The request may have been carried out all the same: a server error can come after the change. */
function isAnswerLost(problem: ApiProblem): boolean {
  return problem.kind !== 'problem' || problem.status === 500 || problem.code === 'internal_error';
}
