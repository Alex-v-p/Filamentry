import { randomId } from './random-id';

/**
 * The `Idempotency-Key` of one form or button. The same request keeps its key, another request gets
 * a new one: a key never goes out with other values. Call `reset` when the result of the request is
 * known.
 */
export class RequestKey {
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

  /** Goes on with a key from before, such as from a draft. */
  restore(key: string, request: unknown): void {
    this.key = key;
    this.fingerprint = stableJson(request);
  }

  /** The next request is a new one, even when it looks the same. */
  reset(): void {
    this.key = null;
    this.fingerprint = null;
  }
}

/** Whether the same request can be sent after it was kept as JSON; a file, for one, is lost. */
export function survivesJson(request: unknown): boolean {
  return stableJson(JSON.parse(JSON.stringify(request ?? null))) === stableJson(request);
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
