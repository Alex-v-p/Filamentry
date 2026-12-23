import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { SessionStore } from '../../core/auth/session-store';
import { SignInPage } from './sign-in-page';

async function openSignIn() {
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
  });

  const http = TestBed.inject(HttpTestingController);
  const fixture = TestBed.createComponent(SignInPage);
  const loading = TestBed.inject(SessionStore).load();
  const element = fixture.nativeElement as HTMLElement;

  http.expectOne('/api/v1/auth/session').flush({
    state: 'signed_out',
    auth_enabled: true,
    insecure_cookie: false,
    insecure_transport: false,
  });
  await loading;
  fixture.detectChanges();

  const type = async (password: string) => {
    const input = element.querySelector('input')!;

    input.value = password;
    input.dispatchEvent(new Event('input'));
    fixture.detectChanges();
  };

  const submit = () => element.querySelector('form')!.dispatchEvent(new Event('submit'));

  return { http, fixture, element, type, submit };
}

describe('sign-in page', () => {
  it('counts down a wait and sends nothing by itself or during it', async () => {
    const { http, fixture, element, type, submit } = await openSignIn();

    vi.useFakeTimers();
    await type('synthetic-password');
    submit();
    http
      .expectOne('/api/v1/auth/sign-in')
      .flush(
        { code: 'too_many_attempts', detail: 'd', context: { retry_after_s: 2 } },
        { status: 429, statusText: 'x' },
      );
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();

    submit();
    http.expectNone('/api/v1/auth/sign-in');

    await vi.advanceTimersByTimeAsync(2500);
    fixture.detectChanges();
    http.expectNone('/api/v1/auth/sign-in');
    expect(element.querySelector('input')!.value).toBe('synthetic-password');

    submit();
    http.expectOne('/api/v1/auth/sign-in');
    vi.useRealTimers();
  });

  it('sends nothing without a password', async () => {
    const { http, submit } = await openSignIn();

    submit();

    http.expectNone('/api/v1/auth/sign-in');
  });
});
