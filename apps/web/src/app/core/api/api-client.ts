import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, throwError } from 'rxjs';

import type { ApiMethod, Operation, PathsWith, RequestArguments, ResponseBody } from './api-types';
import type { paths } from './generated/api';
import { ApiProblem } from './problem';

interface UntypedOptions {
  path?: Record<string, unknown>;
  query?: Record<string, unknown>;
  body?: unknown;
  idempotencyKey?: string;
}

/** Calls the API with types taken from `Paths`. Every failure is an `ApiProblem`. */
export class TypedApi<Paths> {
  private readonly http = inject(HttpClient);

  get<Url extends PathsWith<Paths, 'get'>>(
    url: Url,
    ...args: RequestArguments<Operation<Paths, Url, 'get'>>
  ): Observable<ResponseBody<Operation<Paths, Url, 'get'>>> {
    return this.send('get', url, args[0] as UntypedOptions | undefined);
  }

  post<Url extends PathsWith<Paths, 'post'>>(
    url: Url,
    ...args: RequestArguments<Operation<Paths, Url, 'post'>>
  ): Observable<ResponseBody<Operation<Paths, Url, 'post'>>> {
    return this.send('post', url, args[0] as UntypedOptions | undefined);
  }

  put<Url extends PathsWith<Paths, 'put'>>(
    url: Url,
    ...args: RequestArguments<Operation<Paths, Url, 'put'>>
  ): Observable<ResponseBody<Operation<Paths, Url, 'put'>>> {
    return this.send('put', url, args[0] as UntypedOptions | undefined);
  }

  patch<Url extends PathsWith<Paths, 'patch'>>(
    url: Url,
    ...args: RequestArguments<Operation<Paths, Url, 'patch'>>
  ): Observable<ResponseBody<Operation<Paths, Url, 'patch'>>> {
    return this.send('patch', url, args[0] as UntypedOptions | undefined);
  }

  delete<Url extends PathsWith<Paths, 'delete'>>(
    url: Url,
    ...args: RequestArguments<Operation<Paths, Url, 'delete'>>
  ): Observable<ResponseBody<Operation<Paths, Url, 'delete'>>> {
    return this.send('delete', url, args[0] as UntypedOptions | undefined);
  }

  private send<Result>(
    method: ApiMethod,
    url: string,
    options: UntypedOptions = {},
  ): Observable<Result> {
    const headers: Record<string, string> = {};

    if (options.idempotencyKey) {
      headers['Idempotency-Key'] = options.idempotencyKey;
    }

    return this.http
      .request<Result>(method.toUpperCase(), fillPath(url, options.path), {
        body: options.body,
        params: queryParams(options.query),
        headers,
      })
      .pipe(catchError((error: unknown) => throwError(() => ApiProblem.from(error))));
  }
}

@Injectable({ providedIn: 'root' })
export class ApiClient extends TypedApi<paths> {}

export function fillPath(template: string, values: Record<string, unknown> = {}): string {
  return template.replace(/\{([^}]+)\}/g, (_, name: string) => {
    const value = values[name];

    if (value === undefined || value === null || value === '') {
      throw new Error(`Missing path parameter "${name}" for ${template}`);
    }

    return encodeURIComponent(String(value));
  });
}

/** Leaves out absent values and repeats the name for lists, as FastAPI expects. */
function queryParams(query: Record<string, unknown> = {}): HttpParams {
  let params = new HttpParams();

  for (const [name, value] of Object.entries(query)) {
    const values = Array.isArray(value) ? value : [value];

    for (const item of values) {
      if (item !== undefined && item !== null) {
        params = params.append(name, String(item));
      }
    }
  }

  return params;
}
