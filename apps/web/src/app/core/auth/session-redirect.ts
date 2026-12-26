import { effect, inject, untracked } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRouteSnapshot, NavigationEnd, Router } from '@angular/router';
import { filter } from 'rxjs';

import { requireSignedIn, signInUrl } from './guards';
import { PageHold } from './page-hold';
import { SETUP_PATH, SIGN_IN_PATH } from './return-url';
import { SessionStore } from './session-store';
import { SignInAgain } from './sign-in-again';

/**
 * Leaves the signed-in pages when there turns out to be no session while they are open: signed
 * out here or in another tab, expired, or opened while the server could not be reached. Call in
 * an injection context at start-up.
 */
export function redirectWhenSessionEnds(): void {
  const store = inject(SessionStore);
  const router = inject(Router);
  const hold = inject(PageHold);

  // Before any session can end: it decides whether the page stays for a sign-in over it.
  inject(SignInAgain);

  const leaveIfSessionEnded = () => {
    const state = store.state();

    if ((state !== 'signed_out' && state !== 'setup_required') || hold.isHeld()) {
      return;
    }

    // Before and during a first navigation no page is open yet, and the guard decides.
    if (!isProtected(router.routerState.snapshot.root)) {
      return;
    }

    void router.navigateByUrl(state === 'signed_out' ? signInTarget() : SETUP_PATH);
  };

  // After the owner signed out there is no page to come back to, such as the phone's "More".
  const signInTarget = () => {
    const ending = store.endedHow();
    const wasOwnChoice = ending === 'signed_out' || ending === 'signed_out_everywhere';

    return wasOwnChoice ? SIGN_IN_PATH : signInUrl(router, router.url);
  };

  effect(() => {
    // Only the session state should run this again, not what the check itself reads.
    store.state();
    untracked(leaveIfSessionEnded);
  });

  // The answer can arrive after the guard let a page through and before that page is open, for
  // example while its lazy component is still loading.
  router.events
    .pipe(
      filter((event) => event instanceof NavigationEnd),
      takeUntilDestroyed(),
    )
    .subscribe(leaveIfSessionEnded);
}

function isProtected(route: ActivatedRouteSnapshot): boolean {
  const config = route.routeConfig;
  const guards = [...(config?.canActivate ?? []), ...(config?.canActivateChild ?? [])];

  return guards.includes(requireSignedIn) || route.children.some(isProtected);
}
