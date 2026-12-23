import { Location } from '@angular/common';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { NavigationEnd, Router, provideRouter } from '@angular/router';

import { NavigationMemory } from './navigation-memory';

@Component({ selector: 'app-empty', template: '' })
class Empty {}

describe('NavigationMemory', () => {
  let router: Router;
  let scrollY = 0;

  beforeEach(async () => {
    scrollY = 0;
    vi.spyOn(window, 'scrollTo').mockImplementation(((_: number, top: number) => {
      scrollY = top;
    }) as typeof window.scrollTo);
    Object.defineProperty(window, 'scrollY', { configurable: true, get: () => scrollY });

    TestBed.configureTestingModule({
      providers: [provideRouter([{ path: '**', component: Empty }])],
    });
    router = TestBed.inject(Router);
    router.setUpLocationChangeListener();
    await router.navigateByUrl('/filament');
    TestBed.inject(NavigationMemory).start();
  });

  afterEach(() => vi.restoreAllMocks());

  it('starts a new page at the top and keeps the place when only filters change', async () => {
    scrollY = 500;
    await router.navigateByUrl('/filament?material=petg');

    expect(scrollY).toBe(500);

    await router.navigateByUrl('/planner');

    expect(scrollY).toBe(0);
  });

  it('returns to the place of the history step on Back', async () => {
    scrollY = 640;
    await router.navigateByUrl('/planner');
    scrollY = 20;

    const back = new Promise<void>((resolve) => {
      const events = router.events.subscribe((event) => {
        if (event instanceof NavigationEnd) {
          events.unsubscribe();
          resolve();
        }
      });
    });

    TestBed.inject(Location).back();
    await back;
    await new Promise((resolve) => setTimeout(resolve, 10));

    expect(scrollY).toBe(640);
  });
});
