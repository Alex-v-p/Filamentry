import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Injectable } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { firstValueFrom } from 'rxjs';

import { SessionStore } from '../auth/session-store';
import { ApiClient, TypedApi } from './api-client';
import { CsrfToken } from './csrf-token';
import { correlationInterceptor, csrfInterceptor, sessionInterceptor } from './interceptors';
import { ApiProblem } from './problem';

interface Item {
  id: string;
}

/** Stands for paths that are generated later: the client must need no change for them. */
interface LaterPaths {
  '/api/v1/things/{thing_id}': {
    get: {
      parameters: { path: { thing_id: string }; query?: { tag?: string[]; q?: string | null } };
      responses: { 200: { content: { 'application/json': Item } } };
    };
    patch: {
      parameters: { path: { thing_id: string }; query?: never };
      requestBody: { content: { 'application/json': { name: string } } };
      responses: { 200: { content: { 'application/json': Item } } };
    };
    delete: {
      parameters: { path: { thing_id: string }; query?: never };
      requestBody?: never;
      responses: { 204: { content?: never } };
    };
    post?: never;
  };
  '/api/v1/things/{thing_id}/consume': {
    post: {
      parameters: {
        path: { thing_id: string };
        query?: never;
        header: { 'Idempotency-Key': string };
      };
      requestBody?: never;
      responses: { 204: { content?: never } };
    };
  };
}

@Injectable({ providedIn: 'root' })
class LaterApi extends TypedApi<LaterPaths> {}

const sessionExpired = vi.fn();
const sessionReload = vi.fn();

function setup() {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(
        withInterceptors([correlationInterceptor, csrfInterceptor, sessionInterceptor]),
      ),
      provideHttpClientTesting(),
      { provide: SessionStore, useValue: { expired: sessionExpired, load: sessionReload } },
    ],
  });
  sessionExpired.mockClear();
  sessionReload.mockClear();
  TestBed.inject(CsrfToken).value = 'synthetic-token';

  return {
    api: TestBed.inject(LaterApi),
    http: TestBed.inject(HttpTestingController),
  };
}

async function problemOf(promise: Promise<unknown>): Promise<ApiProblem> {
  return promise.then(
    () => {
      throw new Error('expected a failure');
    },
    (error: ApiProblem) => error,
  );
}

describe('TypedApi', () => {
  it('fills path and query and types the response', async () => {
    const { api, http } = setup();
    const result = firstValueFrom(
      api.get('/api/v1/things/{thing_id}', {
        path: { thing_id: 'a/b' },
        query: { tag: ['one', 'two'], q: null },
      }),
    );

    const call = http.expectOne((request) => request.url === '/api/v1/things/a%2Fb');

    expect(call.request.params.toString()).toBe('tag=one&tag=two');
    expect(call.request.headers.has('X-CSRF-Token')).toBe(false);
    expect(call.request.headers.get('X-Correlation-Id')).toMatch(/^[0-9a-f-]{36}$/);

    call.flush({ id: 'x' });

    const item: Item = await result;

    expect(item.id).toBe('x');
  });

  it('sends the token and the idempotency key with changes', () => {
    const { api, http } = setup();

    api
      .patch('/api/v1/things/{thing_id}', {
        path: { thing_id: '1' },
        body: { name: 'n' },
        idempotencyKey: 'key-12345',
      })
      .subscribe();

    const { request } = http.expectOne('/api/v1/things/1');

    expect(request.method).toBe('PATCH');
    expect(request.body).toEqual({ name: 'n' });
    expect(request.headers.get('X-CSRF-Token')).toBe('synthetic-token');
    expect(request.headers.get('Idempotency-Key')).toBe('key-12345');
  });

  it('refuses a wrong call at compile time', () => {
    const { api } = setup();

    // Never run: only the types are checked.
    const misuse = () => {
      // @ts-expect-error the path parameter is required
      api.get('/api/v1/things/{thing_id}');
      // @ts-expect-error there is no post for this URL
      api.post('/api/v1/things/{thing_id}', { path: { thing_id: '1' } });
      // @ts-expect-error the body is required
      api.patch('/api/v1/things/{thing_id}', { path: { thing_id: '1' } });
      // @ts-expect-error the operation requires an idempotency key
      api.post('/api/v1/things/{thing_id}/consume', { path: { thing_id: '1' } });
    };

    expect(misuse).toBeTypeOf('function');
  });

  it('works with the generated paths', () => {
    const { http } = setup();

    TestBed.inject(ApiClient).get('/api/v1/system/info').subscribe();

    http.expectOne('/api/v1/system/info');
  });

  it('never adds the token or an ID to another host', () => {
    const { http } = setup();

    TestBed.inject(HttpClient).post('https://example.invalid/x', {}).subscribe();

    const { request } = http.expectOne('https://example.invalid/x');

    expect(request.headers.keys()).toEqual([]);
  });
});

describe('ApiProblem', () => {
  async function failWith(status: number, body: unknown) {
    const { api, http } = setup();
    const result = problemOf(
      firstValueFrom(api.delete('/api/v1/things/{thing_id}', { path: { thing_id: '1' } })),
    );

    http.expectOne('/api/v1/things/1').flush(body as object, { status, statusText: 'x' });

    return result;
  }

  it('keeps code, detail, field errors and correlation ID', async () => {
    const problem = await failWith(422, {
      code: 'invalid_input',
      detail: 'Check the values.',
      errors: [{ field: 'name', message: 'required' }],
      correlation_id: 'c-1',
    });

    expect(problem.kind).toBe('problem');
    expect(problem.code).toBe('invalid_input');
    expect(problem.fieldError('name')).toBe('required');
    expect(problem.correlationId).toBe('c-1');
  });

  it('tells an unreachable server apart from an answer', async () => {
    expect((await failWith(502, '<html>Bad gateway</html>')).kind).toBe('unreachable');

    TestBed.resetTestingModule();

    // The API itself can answer 503 with a reason.
    expect((await failWith(503, { code: 'camera_unavailable', detail: 'd' })).kind).toBe('problem');

    TestBed.resetTestingModule();

    expect((await failWith(500, 'oops')).kind).toBe('unexpected');
  });

  it('reports a device without network as offline', () => {
    const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);

    expect(ApiProblem.from(new DOMException('slow', 'TimeoutError')).kind).toBe('offline');

    online.mockRestore();
  });

  it('ends the session on 401, but not for a wrong password', async () => {
    await failWith(401, { code: 'wrong_password', detail: 'd' });

    expect(sessionExpired).not.toHaveBeenCalled();

    TestBed.resetTestingModule();
    await failWith(401, { code: 'not_signed_in', detail: 'd' });

    expect(sessionExpired).toHaveBeenCalledOnce();
  });

  it('reads the session again after a refused change', async () => {
    await failWith(403, { code: 'forbidden', detail: 'd' });

    expect(sessionReload).toHaveBeenCalledOnce();
  });
});
