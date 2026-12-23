import { DestroyRef, Injectable, Signal, WritableSignal, inject, signal } from '@angular/core';

const PREFIX = 'filamentry.';

export interface Preference<Value> {
  readonly value: Signal<Value>;
  set(value: Value): void;
  reset(): void;
}

interface Entry {
  refresh(): void;
}

/**
 * Small choices of this device, such as the theme or a view mode, kept in `localStorage`.
 * Not for the owner's data: these survive signing out.
 */
@Injectable({ providedIn: 'root' })
export class PreferenceStore {
  private readonly entries = new Map<string, Preference<unknown> & Entry>();

  constructor() {
    // Another tab changed a preference.
    const onStorage = (event: StorageEvent) => {
      for (const [name, entry] of this.entries) {
        if (event.key === null || event.key === PREFIX + name) {
          entry.refresh();
        }
      }
    };

    window.addEventListener('storage', onStorage);
    inject(DestroyRef).onDestroy(() => window.removeEventListener('storage', onStorage));
  }

  /** `isValid` rejects stored values that an older version or a hand edit left behind. */
  preference<Value>(
    name: string,
    fallback: Value,
    isValid: (stored: unknown) => stored is Value,
  ): Preference<Value> {
    let entry = this.entries.get(name);

    if (!entry) {
      const value: WritableSignal<Value> = signal(read(name, fallback, isValid));

      entry = {
        value,
        set: (next: unknown) => {
          value.set(next as Value);
          write(name, next);
        },
        reset: () => {
          value.set(fallback);
          write(name, undefined);
        },
        refresh: () => value.set(read(name, fallback, isValid)),
      };
      this.entries.set(name, entry);
    }

    return entry as unknown as Preference<Value>;
  }
}

// Storage can be blocked or full; a preference then only lasts as long as the page.
function read<Value>(
  name: string,
  fallback: Value,
  isValid: (stored: unknown) => stored is Value,
): Value {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(PREFIX + name) ?? 'null');

    return isValid(stored) ? stored : fallback;
  } catch {
    return fallback;
  }
}

function write(name: string, value: unknown): void {
  try {
    if (value === undefined) {
      localStorage.removeItem(PREFIX + name);
    } else {
      localStorage.setItem(PREFIX + name, JSON.stringify(value));
    }
  } catch {
    // Nothing to do: see above.
  }
}
