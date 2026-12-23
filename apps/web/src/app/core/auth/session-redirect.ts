import { effect, inject, untracked } from '@angular/core';
import { Router } from '@angular/router';

import { signInUrl } from './guards';
import { SessionStore } from './session-store';

/**
 * Leaves the signed-in pages when the session ends while they are open: signed out here or in
 * another tab, or expired. Call in an injection context at start-up.
 */
export function redirectWhenSessionEnds(): void {
  const store = inject(SessionStore);
  const router = inject(Router);
  let wasSignedIn = false;

  effect(() => {
    const state = store.state();

    if (wasSignedIn && state === 'signed_out') {
      untracked(() => void router.navigateByUrl(signInUrl(router, router.url)));
    }

    wasSignedIn = state === 'signed_in';
  });
}
