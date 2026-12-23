import { DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import { Observable, firstValueFrom } from 'rxjs';

import { ApiClient } from '../api/api-client';
import { CsrfToken } from '../api/csrf-token';
import type { components } from '../api/generated/api';
import { ApiProblem } from '../api/problem';
import { randomId } from '../api/random-id';
import { SessionCache } from '../data/session-cache';

/** What every sign-in endpoint answers. */
export type SessionInfo = components['schemas']['SessionState'];

export type SessionState = components['schemas']['SessionStatus'];

export const SESSION_CHANNEL = 'filamentry-session';

const FIRST_RETRY_MS = 1000;

const MAX_RETRY_MS = 30_000;

/**
 * Who is signed in. Other tabs are only told that something changed; each one then asks the
 * server itself, so no token or state travels between tabs.
 */
@Injectable({ providedIn: 'root' })
export class SessionStore {
  private readonly api = inject(ApiClient);

  private readonly csrf = inject(CsrfToken);

  private readonly cache = inject(SessionCache);

  private readonly channel =
    typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel(SESSION_CHANNEL);

  /** Raised by every change, so that a slower, older answer cannot undo a newer one. */
  private revision = 0;

  private loading: Promise<void> | null = null;

  /** Sign-ins, sign-outs and password changes still under way. Their answers decide. */
  private changing = 0;

  private confirming = false;

  private retryTimer: ReturnType<typeof setTimeout> | undefined;

  private retryMs = FIRST_RETRY_MS;

  private readonly info = signal<SessionInfo | null>(null);

  private readonly problem = signal<ApiProblem | null>(null);

  readonly session = this.info.asReadonly();

  /** `unknown` until the server answered for the first time. */
  readonly state = computed<SessionState | 'unknown'>(() => this.info()?.state ?? 'unknown');

  readonly loadError = this.problem.asReadonly();

  constructor() {
    if (this.channel) {
      this.channel.onmessage = () => void this.load();
    }

    inject(DestroyRef).onDestroy(() => {
      clearTimeout(this.retryTimer);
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

  load(): Promise<void> {
    const revision = ++this.revision;

    const loading: Promise<void> = firstValueFrom(this.api.get('/api/v1/auth/session')).then(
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
          this.problem.set(ApiProblem.from(error));
          this.retryWhileUnknown();
        }
      },
    );

    this.loading = loading;

    return loading;
  }

  setup(setupToken: string, password: string): Promise<void> {
    const body = { setup_token: setupToken, password };

    // A new key for every try: these pages don't look up a lost answer yet.
    return this.change(this.api.post('/api/v1/auth/setup', { body, idempotencyKey: randomId() }));
  }

  signIn(password: string): Promise<void> {
    return this.change(this.api.post('/api/v1/auth/sign-in', { body: { password } }));
  }

  signOut(): Promise<void> {
    return this.change(this.api.post('/api/v1/auth/sign-out'));
  }

  changePassword(currentPassword: string, newPassword: string): Promise<void> {
    const body = { current_password: currentPassword, new_password: newPassword };

    return this.change(
      this.api.post('/api/v1/auth/change-password', { body, idempotencyKey: randomId() }),
    );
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

  private async change(request: Observable<SessionInfo>): Promise<void> {
    let info: SessionInfo;

    this.changing++;

    try {
      info = await firstValueFrom(request);
    } catch (error) {
      const problem = ApiProblem.from(error);

      this.changing--;

      if (problem.code === 'not_signed_in') {
        this.expired();
      }

      throw problem;
    }

    this.changing--;
    this.revision++;
    this.apply(info);
    this.channel?.postMessage('changed');
  }

  /** Without a first answer there is no CSRF token and no guard decision, so ask again. */
  private retryWhileUnknown(): void {
    if (this.info()) {
      return;
    }

    clearTimeout(this.retryTimer);
    this.retryTimer = setTimeout(() => void this.load(), this.retryMs);
    this.retryMs = Math.min(this.retryMs * 2, MAX_RETRY_MS);
  }

  private apply(info: SessionInfo): void {
    const previous = this.info()?.state;

    clearTimeout(this.retryTimer);
    this.retryMs = FIRST_RETRY_MS;
    this.csrf.value = info.csrf_token ?? null;
    this.problem.set(null);
    this.info.set(info);

    if (previous === 'signed_in' && info.state !== 'signed_in') {
      this.cache.clear();
    }

    if (previous !== undefined && previous !== 'signed_in' && info.state === 'signed_in') {
      this.cache.restore();
    }
  }
}
