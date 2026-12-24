import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { SessionStore } from '../auth/session-store';
import { csrfInterceptor } from './interceptors';

describe('a change on a page that was opened without the server', () => {
  it('asks for the session first and carries its token', async () => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([csrfInterceptor])),
        provideHttpClientTesting(),
      ],
    });

    const http = TestBed.inject(HttpTestingController);
    const session = TestBed.inject(SessionStore);
    const firstRead = session.load();

    http.expectOne('/api/v1/auth/session').flush(null, { status: 502, statusText: 'Bad gateway' });
    await firstRead;

    TestBed.inject(HttpClient).put('/api/v1/library/models/comb/favourite', {}).subscribe();
    http.expectNone('/api/v1/library/models/comb/favourite');
    http.expectOne('/api/v1/auth/session').flush({ state: 'signed_in', csrf_token: 'token-1' });
    await new Promise((resolve) => setTimeout(resolve));

    const change = http.expectOne('/api/v1/library/models/comb/favourite');

    expect(change.request.headers.get('X-CSRF-Token')).toBe('token-1');
    TestBed.resetTestingModule();
  });
});
