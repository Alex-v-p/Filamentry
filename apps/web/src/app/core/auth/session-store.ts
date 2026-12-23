import { DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import { Observable, firstValueFrom } from 'rxjs';

import { CsrfToken } from '../api/csrf-token';
import { ApiProblem } from '../api/problem';
import { SessionCache } from '../data/session-cache';
import { AuthApi, SessionInfo, SessionState } from './auth-api';

export const SESSION_CHANNEL = 'filamentry-session';

/**
 * Who is signed in. Other tabs are only told that something changed; each one then asks the
 * server itself, so no token or state travels between tabs.
 */
@Injectable({ providedIn: 'root' })
export class SessionStore {
  private readonly api = inject(AuthApi);

  private readonly csrf = inject(CsrfToken);

  private readonly cache = inject(SessionCache);

  private readonly channel =
    typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel(SESSION_CHANNEL);

  /** Raised by every change, so that a slower, older answer cannot undo a newer one. */
  private revision = 0;

  private loading: Promise<void> | null = null;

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

    inject(DestroyRef).onDestroy(() => this.channel?.close());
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

    const loading: Promise<void> = firstValueFrom(this.api.session()).then(
      (info) => {
        if (revision !== this.revision) {
          // A newer read or change replaced this one; wait for that instead.
          return this.loading === loading ? undefined : (this.loading ?? undefined);
        }

        return this.apply(info);
      },
      (error: unknown) => {
        if (revision === this.revision) {
          this.problem.set(ApiProblem.from(error));
        }
      },
    );

    this.loading = loading;

    return loading;
  }

  setup(setupToken: string, password: string): Promise<void> {
    return this.change(this.api.setup({ setup_token: setupToken, password }));
  }

  signIn(password: string): Promise<void> {
    return this.change(this.api.signIn({ password }));
  }

  signOut(): Promise<void> {
    return this.change(this.api.signOut());
  }

  changePassword(currentPassword: string, newPassword: string): Promise<void> {
    const body = { current_password: currentPassword, new_password: newPassword };

    return this.change(this.api.changePassword(body));
  }

  /** The API refused a request because the session is gone. */
  expired(): void {
    const current = this.info();

    if (current && current.state !== 'signed_in') {
      return;
    }

    this.revision++;
    this.apply({
      state: 'signed_out',
      auth_enabled: true,
      expires_at: null,
      csrf_token: null,
    });
    this.channel?.postMessage('changed');
  }

  private async change(request: Observable<SessionInfo>): Promise<void> {
    let info: SessionInfo;

    try {
      info = await firstValueFrom(request);
    } catch (error) {
      throw ApiProblem.from(error);
    }

    this.revision++;
    this.apply(info);
    this.channel?.postMessage('changed');
  }

  private apply(info: SessionInfo): void {
    const wasSignedIn = this.info()?.state === 'signed_in';

    this.csrf.value = info.csrf_token;
    this.problem.set(null);
    this.info.set(info);

    if (wasSignedIn && info.state !== 'signed_in') {
      this.cache.clear();
    }
  }
}
