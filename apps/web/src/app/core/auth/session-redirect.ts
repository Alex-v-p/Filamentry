import { effect, inject, untracked } from '@angular/core';
import { ActivatedRouteSnapshot, Router } from '@angular/router';

import { requireSignedIn, signInUrl } from './guards';
import { SETUP_PATH } from './return-url';
import { SessionStore } from './session-store';

/**
 * Leaves the signed-in pages when there turns out to be no session while they are open: signed
 * out here or in another tab, expired, or opened while the server could not be reached. Call in
 * an injection context at start-up.
 */
export function redirectWhenSessionEnds(): void {
  const store = inject(SessionStore);
  const router = inject(Router);

  effect(() => {
    const state = store.state();

    if (state !== 'signed_out' && state !== 'setup_required') {
      return;
    }

    untracked(() => {
      // Before and during a first navigation no page is open yet, and the guard decides.
      if (!isProtected(router.routerState.snapshot.root)) {
        return;
      }

      const target = state === 'signed_out' ? signInUrl(router, router.url) : SETUP_PATH;

      void router.navigateByUrl(target);
    });
  });
}

function isProtected(route: ActivatedRouteSnapshot): boolean {
  const config = route.routeConfig;
  const guards = [...(config?.canActivate ?? []), ...(config?.canActivateChild ?? [])];

  return guards.includes(requireSignedIn) || route.children.some(isProtected);
}
