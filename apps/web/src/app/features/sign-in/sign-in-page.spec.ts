import { LiveAnnouncer } from '@angular/cdk/a11y';
import { provideHttpClient } from '@angular/common/http';
import {
  HttpTestingController,
  TestRequest,
  provideHttpClientTesting,
} from '@angular/common/http/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { SessionStore } from '../../core/auth/session-store';
import { NavigationMemory } from '../../core/shell/navigation-memory';
import { SignInPage } from './sign-in-page';

@Component({ template: '' })
class Empty {}

async function openSignIn(isOverHttp = false) {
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
    demo_offered: false,
    insecure_cookie: false,
    insecure_transport: isOverHttp,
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

  it('reads a wait out once while the note and the button count down together', async () => {
    const { http, fixture, element, type, submit } = await openSignIn();
    const announced = vi.spyOn(TestBed.inject(LiveAnnouncer), 'announce');

    vi.useFakeTimers();
    await type('synthetic-password');
    submit();
    http
      .expectOne('/api/v1/auth/sign-in')
      .flush(
        { code: 'too_many_attempts', detail: 'd', context: { retry_after_s: 8 } },
        { status: 429, statusText: 'x' },
      );
    await vi.advanceTimersByTimeAsync(7000);
    fixture.detectChanges();

    const note = element.querySelector('app-note')!;

    expect(note.textContent).toContain('Wait 1 second');
    expect(element.querySelector('button[type="submit"]')!.textContent).toContain(
      'Try again in 1 s',
    );
    expect(note.querySelector('[role]')).toBeNull();
    expect(announced).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });

  it('keeps the focus in the field when the owner comes from another page', async () => {
    vi.spyOn(window, 'scrollTo').mockImplementation(() => undefined);
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([
          { path: '', component: Empty },
          { path: 'sign-in', component: SignInPage },
        ]),
      ],
    });

    const http = TestBed.inject(HttpTestingController);
    const loading = TestBed.inject(SessionStore).load();

    http.expectOne('/api/v1/auth/session').flush({
      state: 'signed_out',
      auth_enabled: true,
      demo_offered: false,
      insecure_cookie: false,
      insecure_transport: false,
    });
    await loading;

    const harness = await RouterTestingHarness.create('/');

    TestBed.inject(NavigationMemory).start();
    await harness.navigateByUrl('/sign-in');
    // The title would get the focus a moment after the navigation.
    await new Promise((resolve) => setTimeout(resolve, 20));
    await harness.fixture.whenStable();

    expect(document.activeElement).toBe(harness.routeNativeElement!.querySelector('input'));
  });

  it('tries the app again when it is still shown although signed in', async () => {
    const { http, submit } = await openSignIn();
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(false);
    const reading = TestBed.inject(SessionStore).load();

    http.expectOne('/api/v1/auth/session').flush({
      state: 'signed_in',
      auth_enabled: true,
      demo_offered: false,
      insecure_cookie: false,
      insecure_transport: false,
      csrf_token: 'synthetic-token',
    });
    await reading;
    TestBed.tick();
    navigate.mockClear();

    submit();

    expect(navigate).toHaveBeenCalledWith('/');
    http.expectNone('/api/v1/auth/sign-in');
  });

  it('explains a missing password on the first tap without sending anything', async () => {
    const { element, fixture, http } = await openSignIn();

    element.querySelector<HTMLButtonElement>('button[type="submit"]')!.click();
    await fixture.whenStable();

    expect(element.querySelector('app-submit-summary')?.textContent).toContain(
      'Type your password first.',
    );
    expect(document.activeElement).toBe(element.querySelector('input'));
    http.expectNone('/api/v1/auth/sign-in');
  });

  it('has no password field when it was opened over http', async () => {
    const { element } = await openSignIn(true);

    expect(element.querySelector('input')).toBeNull();
  });

  it.each([
    [
      'no answer within 15 s',
      async () => {
        await vi.advanceTimersByTimeAsync(15_000);
      },
    ],
    [
      'no connection',
      async (request: TestRequest) => {
        request.error(new ProgressEvent('error'));
      },
    ],
  ])('reads the session until the server answers after %s', async (_, lose) => {
    const { http, fixture, element, type, submit } = await openSignIn();

    vi.useFakeTimers();
    await type('synthetic-password');
    submit();
    await lose(http.expectOne('/api/v1/auth/sign-in'));
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();

    expect(element.querySelector('form')).toBeNull();

    await vi.advanceTimersByTimeAsync(10_000);
    http.expectOne('/api/v1/auth/session').error(new ProgressEvent('error'));
    await vi.advanceTimersByTimeAsync(10_000);
    http.expectOne('/api/v1/auth/session').flush({
      state: 'signed_out',
      auth_enabled: true,
      demo_offered: false,
      insecure_cookie: false,
      insecure_transport: false,
    });
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();
    vi.useRealTimers();
    await fixture.whenStable();

    expect(element.querySelector('input')!.value).toBe('synthetic-password');
  });
});
