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
    sessionStorage.clear();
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

  async function travel(go: (location: Location) => void): Promise<void> {
    const arrived = new Promise<void>((resolve) => {
      const events = router.events.subscribe((event) => {
        if (event instanceof NavigationEnd) {
          events.unsubscribe();
          resolve();
        }
      });
    });

    go(TestBed.inject(Location));
    await arrived;
    await new Promise((resolve) => setTimeout(resolve, 10));
  }

  it('returns to the place of the history step on Back, Forward and Back again', async () => {
    scrollY = 640;
    await router.navigateByUrl('/planner');
    scrollY = 20;

    await travel((location) => location.back());

    expect(scrollY).toBe(640);

    scrollY = 700;
    await travel((location) => location.forward());

    expect(scrollY).toBe(20);

    await travel((location) => location.back());

    expect(scrollY).toBe(700);
  });

  it('keeps the place of a page that was left again before it had loaded', async () => {
    scrollY = 640;
    await router.navigateByUrl('/planner');
    // The page is still short, so scrolling back to its place doesn't work yet.
    vi.mocked(window.scrollTo).mockImplementation(() => undefined);
    scrollY = 0;
    await travel((location) => location.back());
    await travel((location) => location.forward());

    vi.mocked(window.scrollTo).mockImplementation(((_: number, top: number) => {
      scrollY = top;
    }) as typeof window.scrollTo);
    await travel((location) => location.back());

    expect(scrollY).toBe(640);
  });

  it('puts the focus back on the item you came from, or else on the title', async () => {
    const page = document.body.appendChild(document.createElement('main'));

    page.innerHTML = '<h1>Filament</h1><a href="/filament/1">A</a><a href="/filament/2">B</a>';
    page.querySelectorAll('a')[1].focus();
    await router.navigateByUrl('/planner');
    (document.activeElement as HTMLElement).blur();

    await travel((location) => location.back());

    expect(document.activeElement?.textContent).toBe('B');

    await travel((location) => location.forward());

    expect(document.activeElement?.textContent).toBe('Filament');

    page.remove();
  });

  it('moves the focus from a field that stays across pages to the title of the new page', async () => {
    const header = document.body.appendChild(document.createElement('header'));
    const page = document.body.appendChild(document.createElement('main'));

    header.innerHTML = '<input type="search" />';
    page.innerHTML = '<h1>Library</h1>';
    header.querySelector('input')?.focus();
    await router.navigateByUrl('/planner');
    await new Promise((resolve) => setTimeout(resolve, 10));

    expect(document.activeElement?.textContent).toBe('Library');

    header.remove();
    page.remove();
  });
});
