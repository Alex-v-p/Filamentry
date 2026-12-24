import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, RouterOutlet, provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { PageChrome } from '../../../core/shell/page-chrome';
import { filamentRoutes } from '../filament.routes';

@Component({ selector: 'app-host', imports: [RouterOutlet], template: '<router-outlet />' })
class Host {}

describe('Filament addresses', () => {
  let harness: RouterTestingHarness;

  async function go(url: string): Promise<void> {
    await TestBed.inject(Router).navigateByUrl(url);
    await settle();
  }

  async function settle(): Promise<void> {
    // A drawer opens after the navigation, and takes its own step in the history a tick later.
    await new Promise((resolve) => setTimeout(resolve, 20));
    harness.detectChanges();
  }

  beforeEach(async () => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter(
          [{ path: 'filament', component: Host, children: filamentRoutes }],
          withComponentInputBinding(),
        ),
      ],
    });
    TestBed.inject(PageChrome);
    // So that a step back in the history reaches the router, as in the app.
    TestBed.inject(Router).setUpLocationChangeListener();
    harness = await RouterTestingHarness.create();
  });

  const shown = (selector: string) => !!document.querySelector(selector);

  afterEach(async () => {
    await go('/filament');
  });

  it('keeps the spool’s page under the weigh drawer that was opened from it', async () => {
    await go('/filament/spools/black-b');
    await go('/filament/weigh?spool=black-b');

    expect(shown('app-weigh-drawer')).toBe(true);
    expect(shown('app-spool-page')).toBe(true);
  });

  it('shows the list under a drawer that was opened directly', async () => {
    await go('/filament/slots/holder');

    expect(shown('app-slot-drawer')).toBe(true);
    expect(shown('app-filament-page')).toBe(true);
  });

  it('shows the spool under its edit drawer, also when opened directly', async () => {
    await go('/filament/spools/black-b/edit');

    expect(shown('app-edit-spool-drawer')).toBe(true);
    expect(shown('app-spool-page')).toBe(true);
  });

  it('takes the drawer away when the address no longer names it', async () => {
    await go('/filament/add');
    await go('/filament');

    expect(shown('app-add-spool-drawer')).toBe(false);
  });

  async function closeDrawer(): Promise<void> {
    document.querySelector<HTMLElement>('[aria-label="Close"], [aria-label="Back"]')!.click();
    await settle();
  }

  it('goes a step back when a drawer that was opened in the app is closed', async () => {
    await go('/filament/spools/black-b');
    await go('/filament/weigh?spool=black-b');
    await closeDrawer();

    expect(TestBed.inject(Router).url).toBe('/filament/spools/black-b');
    expect(shown('app-weigh-drawer')).toBe(false);
  });

  it('leads to the list when a drawer that was opened directly is closed', async () => {
    await go('/filament/add');
    await closeDrawer();

    expect(TestBed.inject(Router).url).toBe('/filament');
    expect(shown('app-add-spool-drawer')).toBe(false);
  });
});
