import { Injectable } from '@angular/core';

/** Everything that holds the owner's data registers here, so that signing out can empty it. */
@Injectable({ providedIn: 'root' })
export class SessionCache {
  private readonly clearers = new Set<() => void>();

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
