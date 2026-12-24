import { inject } from '@angular/core';
import {
  CanActivateChildFn,
  CanActivateFn,
  CanDeactivateFn,
  Router,
  UrlTree,
} from '@angular/router';

import { PageHold } from './page-hold';
import { RETURN_URL_PARAM, SETUP_PATH, SIGN_IN_PATH, safeReturnUrl } from './return-url';
import { SessionState, SessionStore } from './session-store';
import { SessionWait } from './session-wait';

/**
 * Allows a route in one session state and sends the others where they belong. When the session
 * cannot be read at all, the route opens so that the page can show that the server is
 * unreachable; the API still refuses every data request.
 */
function requireState(required: SessionState): CanActivateFn {
  return async (route, navigation) => {
    const store = inject(SessionStore);
    const router = inject(Router);
    const sessionWait = inject(SessionWait);

    await sessionWait.during(store.ensureLoaded());

    const state = store.state();

    if (state === 'unknown' || state === required) {
      return true;
    }

    return redirectFor(router, state, navigation.url, route.queryParams[RETURN_URL_PARAM]);
  };
}

function redirectFor(
  router: Router,
  state: SessionState,
  requestedUrl: string,
  returnUrl: unknown,
): UrlTree {
  if (state === 'setup_required') {
    return router.createUrlTree([SETUP_PATH]);
  }

  if (state === 'signed_out') {
    return signInUrl(router, requestedUrl);
  }

  return router.parseUrl(safeReturnUrl(returnUrl));
}

export function signInUrl(router: Router, requestedUrl: string): UrlTree {
  const returnTo = safeReturnUrl(requestedUrl);

  return router.createUrlTree([SIGN_IN_PATH], {
    queryParams: returnTo === '/' ? {} : { [RETURN_URL_PARAM]: returnTo },
  });
}

export const requireSignedIn: CanActivateFn = requireState('signed_in');

export const requireSignedOut: CanActivateFn = requireState('signed_out');

/**
 * For the setup page, which opens in every state: with a password set it says that setup was done.
 */
export const loadSession: CanActivateFn = async () => {
  const store = inject(SessionStore);
  const sessionWait = inject(SessionWait);

  await sessionWait.during(store.ensureLoaded());

  return true;
};

/** While "Sign in again" lies over a page, nothing leads away from it, also not Back. */
export const stayWhileSigningIn: CanDeactivateFn<unknown> & CanActivateChildFn = () =>
  !inject(PageHold).isHeld();
