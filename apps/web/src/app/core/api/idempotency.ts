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
    return defer(() => {
      const key = this.keyFor(request);

      return send(key).pipe(
        tap(() => {
          // A newer request may hold the key by now; its retry still needs it.
          if (this.key === key) {
            this.reset();
          }
        }),
      );
    });
  }
}

/** JSON with sorted keys, so that the order in which a form was filled makes no difference. */
function stableJson(value: unknown): string {
  return JSON.stringify(value ?? null, (_, item: unknown) => {
    if (item === null || typeof item !== 'object' || Array.isArray(item)) {
      return item;
    }

    if (item instanceof FormData) {
      // The sort is stable, so repeated fields keep their order.
      return { formData: [...item].sort(([first], [second]) => first.localeCompare(second)) };
    }

    // The bytes cannot be read at once; these tell the files an owner picks apart.
    if (item instanceof File) {
      return { file: [item.name, item.size, item.type, item.lastModified] };
    }

    // These would all turn into `{}` and share one key.
    if (item instanceof Blob || item instanceof Map || item instanceof Set) {
      throw new TypeError('This value cannot be part of a request fingerprint.');
    }

    return Object.fromEntries(
      Object.entries(item).sort(([first], [second]) => first.localeCompare(second)),
    );
  });
}
