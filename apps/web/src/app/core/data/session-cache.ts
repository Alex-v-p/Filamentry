import { Injectable, signal } from '@angular/core';

/** Everything that holds the owner's data registers here, so that signing out can empty it. */
@Injectable({ providedIn: 'root' })
export class SessionCache {
  private readonly clearers = new Set<() => void>();

  private readonly restored = signal(0);

  /** Rises on every new sign-in, so that what was emptied can load again. */
  readonly generation = this.restored.asReadonly();

  restore(): void {
    this.restored.update((count) => count + 1);
  }

  /** Returns a function that takes the registration back. */
  register(clear: () => void): () => void {
    this.clearers.add(clear);

    return () => this.clearers.delete(clear);
  }

  clear(): void {
    for (const clear of [...this.clearers]) {
      clear();
    }
  }
}
