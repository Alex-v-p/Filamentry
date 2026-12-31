import { HttpErrorResponse, HttpInterceptorFn, HttpResponse } from '@angular/common/http';
import { Injector, inject } from '@angular/core';
import { catchError, from, switchMap, tap, throwError } from 'rxjs';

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

/**
 * The token comes with the session answer. A page that was opened while the server was away may not
 * have one yet, so a change first asks for the session; without it the server would refuse.
 */
export const csrfInterceptor: HttpInterceptorFn = (request, next) => {
  const csrf = inject(CsrfToken);

  if (SAFE_METHODS.has(request.method) || !isOwnApi(request.url)) {
    return next(request);
  }

  const send = () => {
    const token = csrf.value;

    return next(token ? request.clone({ setHeaders: { 'X-CSRF-Token': token } }) : request);
  };

  // Signing in and setting up are what the session read is for; they never wait for it.
  if (csrf.value || request.url.startsWith('/api/v1/auth/')) {
    return send();
  }

  const session = inject(SessionStore);

  return session.isUnanswered() ? from(session.ensureLoaded()).pipe(switchMap(send)) : send();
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
