import { HttpInterceptorFn, HttpResponse } from '@angular/common/http';
import { Injector, inject } from '@angular/core';
import { tap } from 'rxjs';

import { ApiProblem } from '../api/problem';
import { CONNECTION_PROBE, Connection } from './connection';

/** Tells the connection monitor which API requests got an answer. */
export const connectionInterceptor: HttpInterceptorFn = (request, next) => {
  if (!request.url.startsWith('/api/')) {
    return next(request);
  }

  const injector = inject(Injector);
  const isData = request.method === 'GET' && !request.context.get(CONNECTION_PROBE);

  return next(request).pipe(
    tap({
      next: (event) => {
        if (event instanceof HttpResponse) {
          injector.get(Connection).answered(isData);
        }
      },
      error: (error: unknown) => {
        const connection = injector.get(Connection);

        // A refusal is an answer too: the server is there.
        if (ApiProblem.from(error).isConnectionProblem) {
          connection.missed();
        } else {
          connection.answered(false);
        }
      },
    }),
  );
};
