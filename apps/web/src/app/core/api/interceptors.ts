import { HttpErrorResponse, HttpInterceptorFn, HttpResponse } from '@angular/common/http';
import { Injector, inject } from '@angular/core';
import { catchError, tap, throwError } from 'rxjs';

import { PageHold } from '../auth/page-hold';
import { SessionStore } from '../auth/session-store';
import { ServerClock } from '../format/server-clock';
import { CsrfToken } from './csrf-token';
import { ApiProblem } from './problem';
import { randomId } from './random-id';

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

/** Only this app's own API gets the token and the correlation ID, never another host. */
function isOwnApi(url: string): boolean {
  return url.startsWith('/api/');
}

export const csrfInterceptor: HttpInterceptorFn = (request, next) => {
  const token = inject(CsrfToken).value;

  if (!token || SAFE_METHODS.has(request.method) || !isOwnApi(request.url)) {
    return next(request);
  }

  return next(request.clone({ setHeaders: { 'X-CSRF-Token': token } }));
};

export const correlationInterceptor: HttpInterceptorFn = (request, next) => {
  if (!isOwnApi(request.url) || request.headers.has('X-Correlation-Id')) {
    return next(request);
  }

  return next(request.clone({ setHeaders: { 'X-Correlation-Id': randomId() } }));
};

/** Answers that are never cached, so their `Date` header is the server's time right now. */
const UNCACHED_PREFIXES = ['/api/v1/printer/', '/api/v1/auth/session'];

export const serverTimeInterceptor: HttpInterceptorFn = (request, next) => {
  if (!UNCACHED_PREFIXES.some((prefix) => request.url.startsWith(prefix))) {
    return next(request);
  }

  const clock = inject(ServerClock);
  const sentAtMs = Date.now();

  return next(request).pipe(
    tap((event) => {
      if (event instanceof HttpResponse) {
        clock.observe(event.headers.get('Date'), sentAtMs);
      }
    }),
  );
};

/**
 * A 401 makes the session be checked and ended in this tab. A 403 on a change can mean that another tab signed in
 * again and replaced the token, so the session is read again; the change is not repeated.
 */
export const sessionInterceptor: HttpInterceptorFn = (request, next) => {
  const injector = inject(Injector);
  const hold = inject(PageHold);
  const isChange =
    isOwnApi(request.url) &&
    !SAFE_METHODS.has(request.method) &&
    !request.url.startsWith('/api/v1/auth/');

  // Nothing is sent while the page waits for a sign-in. The caller gets what the server would say.
  if (isChange && hold.isHeld()) {
    hold.refuseSave();
    // Should this tab have missed a sign-in elsewhere, it notices now.
    void injector.get(SessionStore).load();

    const body = { code: 'not_signed_in', detail: 'Your session ended. Sign in to save.' };

    return throwError(() => new HttpErrorResponse({ status: 401, error: body, url: request.url }));
  }

  return next(request).pipe(
    catchError((error: unknown) => {
      if (error instanceof HttpErrorResponse && isOwnApi(request.url)) {
        const code = ApiProblem.from(error).code;

        // A wrong password on the sign-in forms is also a 401, with another code.
        if (error.status === 401 && code === 'not_signed_in') {
          injector.get(SessionStore).expired();
        }

        if (error.status === 403 && !SAFE_METHODS.has(request.method)) {
          void injector.get(SessionStore).load();
        }
      }

      return throwError(() => error);
    }),
  );
};
