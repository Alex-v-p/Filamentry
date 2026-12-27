import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { markDeviceCopy } from '../../features/library/data/clear-device-copy';
import { Connection } from '../shell/connection';
import { loadSession, requireSignedIn, requireSignedOut } from './guards';
import { SessionInfo } from './session-store';

@Component({ template: '' })
class Empty {}

const SIGNED_OUT: SessionInfo = {
  state: 'signed_out',
  auth_enabled: true,
  demo_offered: false,
  insecure_cookie: false,
  insecure_transport: false,
};

const notice = () => document.querySelector('app-session-wait');

function setup() {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      provideRouter([
        { path: 'models', component: Empty, canActivate: [requireSignedIn] },
        { path: 'sign-in', component: Empty, canActivate: [requireSignedOut] },
        { path: 'setup', component: Empty, canActivate: [loadSession] },
      ]),
    ],
  });

  return { http: TestBed.inject(HttpTestingController), router: TestBed.inject(Router) };
}

afterEach(() => {
  vi.useRealTimers();
  TestBed.resetTestingModule();
  document.body.innerHTML = '';
});

describe('the first read of the session', () => {
  it.each(['/models', '/sign-in', '/setup'])(
    'says that it is loading while %s waits for a slow answer',
    async (address) => {
      vi.useFakeTimers();
      const { http, router } = setup();
      const navigation = router.navigateByUrl(address);

      await vi.advanceTimersByTimeAsync(299);
      expect(notice()).toBeNull();

      await vi.advanceTimersByTimeAsync(1);
      expect(notice()).not.toBeNull();

      http.expectOne('/api/v1/auth/session').flush(SIGNED_OUT);
      await vi.advanceTimersByTimeAsync(0);
      await navigation;

      expect(notice()).toBeNull();
    },
  );

  it('opens a page that has a kept library after 5 s, as offline', async () => {
    vi.useFakeTimers();
    markDeviceCopy();
    const { router } = setup();
    const navigation = router.navigateByUrl('/models');

    await vi.advanceTimersByTimeAsync(5_000);
    await navigation;

    expect(router.url).toBe('/models');
    expect(TestBed.inject(Connection).isOffline()).toBe(true);
    localStorage.clear();
  });

  it('shows nothing for a quick answer', async () => {
    vi.useFakeTimers();
    const { http, router } = setup();
    const navigation = router.navigateByUrl('/sign-in');

    await vi.advanceTimersByTimeAsync(100);
    http.expectOne('/api/v1/auth/session').flush(SIGNED_OUT);
    await vi.advanceTimersByTimeAsync(1000);
    await navigation;

    expect(notice()).toBeNull();
  });
});
