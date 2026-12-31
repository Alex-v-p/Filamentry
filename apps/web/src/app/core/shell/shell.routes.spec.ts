import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Title } from '@angular/platform-browser';
import {
  Route,
  Router,
  RouterOutlet,
  provideRouter,
  withComponentInputBinding,
} from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { leavePageGuard } from '../../shared/ui/surface';
import { guardPages } from './guard-pages';
import { MENU_ENTRIES } from './menu-entries';
import { PageChrome } from './page-chrome';
import { shellRoutes } from './shell.routes';

@Component({ selector: 'app-host', imports: [RouterOutlet], template: '<router-outlet />' })
class Host {}

describe('guardPages', () => {
  it('puts the guard on every page, also on pages inside, and keeps their own guards', () => {
    const own = () => true;
    const [list, plain] = guardPages([
      {
        path: '',
        component: Host,
        canDeactivate: [own],
        children: [{ path: ':id', component: Host }],
      },
      { path: 'old', redirectTo: '' },
    ]);

    expect(list.canDeactivate).toEqual([own, leavePageGuard]);
    expect(list.children?.[0].canDeactivate).toEqual([leavePageGuard]);
    expect(plain.canDeactivate).toBeUndefined();
  });
});

describe('shell routes', () => {
  async function open(url: string) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(
          [{ path: '', component: Host, children: shellRoutes }],
          withComponentInputBinding(),
        ),
      ],
    });
    const chrome = TestBed.inject(PageChrome);
    const harness = await RouterTestingHarness.create(url);

    harness.detectChanges();
    await harness.fixture.whenStable();

    return {
      page: chrome.page(),
      host: harness.fixture.nativeElement as HTMLElement,
      text: harness.fixture.nativeElement.textContent as string,
      links: [...(harness.fixture.nativeElement as HTMLElement).querySelectorAll('a')].map((link) =>
        link.getAttribute('href'),
      ),
      title: TestBed.inject(Title).getTitle(),
    };
  }

  it('opens AI settings from the AI menu address', async () => {
    const { host } = await open('/ai');

    expect(TestBed.inject(Router).url).toBe('/settings/ai');
    expect(host.querySelector('app-ai-settings-page')).toBeTruthy();
  });

  it('lets the printer overview render the only page title on a phone', async () => {
    const { page, title } = await open('/printer');

    expect(page?.hideBarTitle).toBe(true);
    expect(title).toBe('Printer, Filamentry');
  });

  it('leads from no menu entry to a page that isn’t there', async () => {
    for (const entry of MENU_ENTRIES) {
      const route = shellRoutes.find((one) => `/${one.path}` === entry.path)!;
      const pages = (await route.loadChildren!()) as Route[];

      expect(pages[0].data?.['built'], entry.label).not.toBe(false);
    }
  });

  it('resolves an Activity run link to the run details on AI settings', async () => {
    await open('/ai/runs/example');

    expect(TestBed.inject(Router).url).toContain('/settings/ai?run=example');
    expect(document.querySelector('app-ai-run-details')).toBeTruthy();
  });

  it('keeps the Planner tab marked on the projects', async () => {
    const { title, page } = await open('/projects');

    expect(title).toBe('Projects, Filamentry');
    expect(page?.destination).toBe('planner');
  });

  it('opens the library at the root', async () => {
    expect((await open('/')).title).toBe('Library, Filamentry');
  });

  it('has the plus in the phone’s bar that leads to adding a model', async () => {
    expect((await open('/')).page?.actions).toEqual([
      expect.objectContaining({ label: 'Add model', link: '/add', needsConnection: true }),
    ]);
  });

  it('shows the not-found page for an unknown address', async () => {
    const { text, page } = await open('/no/such/page');

    expect(text).toContain('can’t find this page');
    expect(page?.destination).toBeUndefined();
  });
});
