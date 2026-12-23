import { Observable, defer, tap } from 'rxjs';

import { randomId } from './random-id';

/**
 * One thing the owner wants to happen, such as saving one weigh-in. A retry sends the same
 * `Idempotency-Key`; a changed request or a new intent after success gets a new one.
 * Keep one instance per form or button.
 */
export class UserIntent {
  private key: string | null = null;

  private fingerprint: string | null = null;

  keyFor(request: unknown): string {
    const fingerprint = stableJson(request);

    if (this.key === null || fingerprint !== this.fingerprint) {
      this.key = randomId();
      this.fingerprint = fingerprint;
    }

    return this.key;
  }

  /** The next request is a new intent, even when it looks the same. */
  reset(): void {
    this.key = null;
    this.fingerprint = null;
  }

  /** Wraps one attempt. A failure keeps the key, so that retrying cannot do the work twice. */
  run<Result>(request: unknown, send: (key: string) => Observable<Result>): Observable<Result> {
    return defer(() => send(this.keyFor(request))).pipe(tap(() => this.reset()));
  }
}

/** JSON with sorted keys, so that the order in which a form was filled makes no difference. */
function stableJson(value: unknown): string {
  return JSON.stringify(value ?? null, (_, item: unknown) => {
    if (item === null || typeof item !== 'object' || Array.isArray(item)) {
      return item;
    }

    return Object.fromEntries(
      Object.entries(item).sort(([first], [second]) => first.localeCompare(second)),
    );
  });
}
