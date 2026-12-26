import { inject } from '@angular/core';
import {
  CanActivateChildFn,
  CanActivateFn,
  CanDeactivateFn,
  Router,
  UrlTree,
} from '@angular/router';

import { hasDeviceCopy } from '../../features/library/data/clear-device-copy';
import { Connection } from '../shell/connection';
import { PageHold } from './page-hold';
import { RETURN_URL_PARAM, SETUP_PATH, SIGN_IN_PATH, safeReturnUrl } from './return-url';
import { SessionState, SessionStore } from './session-store';
import { SessionWait } from './session-wait';

const SESSION_WAIT_WITH_COPY_MS = 5_000;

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
    const connection = inject(Connection);

    // With a library kept on this device there is something to show without the server.
    const hasSomethingToShow =
      required === 'signed_in' && store.state() === 'unknown' && hasDeviceCopy();
    const read = store.ensureLoaded();

    await sessionWait.during(hasSomethingToShow ? waitBriefly(read, connection) : read);

    const state = store.state();

    if (state === 'unknown' || state === required) {
      return true;
    }

    return redirectFor(router, state, navigation.url, route.queryParams[RETURN_URL_PARAM]);
  };
}

/**
 * Waits no longer than a status request gets (docs/design/D0.md, "Offline"). A small status request
 * goes along, so that a server that doesn't answer has missed two and the banner can show at once.
 */
async function waitBriefly(read: Promise<void>, connection: Connection): Promise<void> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const tooLong = new Promise<'too long'>((resolve) => {
    timer = setTimeout(() => resolve('too long'), SESSION_WAIT_WITH_COPY_MS);
  });

  connection.tryNow();

  if ((await Promise.race([read, tooLong])) === 'too long') {
    connection.missed();
  }

  clearTimeout(timer);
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
