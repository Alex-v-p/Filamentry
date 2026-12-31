import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withNavigationErrorHandler } from '@angular/router';

import { routes } from '../app.routes';
import { UnsavedChanges } from '../shared/ui/surface/leave-page';
import { injectSurface } from '../shared/ui/surface/open-surface';
import { Surfaces } from '../shared/ui/surface/surfaces';
import { PageHold } from './auth/page-hold';
import {
  LOAD_ADDRESS,
  handlePageLoadFailure,
  loadFromServer,
  markLoadFailures,
} from './page-load-failure';

@Component({ template: '' })
class Empty {}

/** A drawer with a typed weight, which asks before it closes. */
@Component({ selector: 'app-weight-drawer', template: '<input value="412" />' })
class WeightDrawer {
  constructor() {
    const surface = injectSurface<() => void>();

    surface.guardClose(() => {
      surface.data();
      return false;
    });
  }
}

const RUNNING = 'main-AAAAAAAA.js';

const UPDATED = 'main-BBBBBBBB.js';

const FILE_GONE = 'Failed to fetch dynamically imported module: /chunk-AAAAAAAA.js';

/** What the server answers for the app's start page; null: nothing answers. */
let serverRuns: string | null;

const message = () => document.querySelector<HTMLElement>('app-page-load-failed');

const question = () => document.querySelector<HTMLElement>('app-leave-page');

/** There is one window at a time. */
const press = (label: string) =>
  [...document.querySelectorAll('button')]
    .find((button) => button.textContent!.trim() === label)!
    .click();

/** An app where the file of every page but `/` fails to load. */
async function openApp({ failure = FILE_GONE, startAt = '/' as string | null } = {}) {
  const load = vi.fn();
  const fail = () => Promise.reject(new TypeError(failure));

  TestBed.configureTestingModule({
    providers: [
      provideRouter(
        markLoadFailures([
          { path: '', component: Empty },
          { path: 'other', component: Empty },
          { path: 'guide', loadComponent: fail },
          { path: 'area', loadChildren: fail },
          {
            path: 'nested',
            loadChildren: () => Promise.resolve([{ path: '', loadComponent: fail }]),
          },
          {
            path: 'guarded',
            component: Empty,
            canActivate: [
              () => {
                throw new Error('Something else broke');
              },
            ],
          },
        ]),
        withNavigationErrorHandler(handlePageLoadFailure),
      ),
      { provide: LOAD_ADDRESS, useValue: load },
    ],
  });

  const router = TestBed.inject(Router);

  if (startAt !== null) {
    await router.navigateByUrl(startAt);
  }

  const visit = (address = '/guide?from=here') =>
    router.navigateByUrl(address).catch(() => undefined);

  return { load, visit, router };
}

const pause = () => new Promise((resolve) => setTimeout(resolve, 20));

beforeEach(() => {
  const script = document.createElement('script');

  script.type = 'module';
  script.setAttribute('src', RUNNING);
  script.dataset['test'] = '';
  document.head.append(script);

  serverRuns = RUNNING;
  vi.stubGlobal('fetch', () =>
    serverRuns === null
      ? Promise.reject(new TypeError('Failed to fetch'))
      : Promise.resolve(new Response(`<script type="module" src="${serverRuns}"></script>`)),
  );
});

afterEach(() => {
  TestBed.resetTestingModule();
  vi.unstubAllGlobals();
  sessionStorage.clear();
  document.querySelector('script[data-test]')!.remove();
  document.body.innerHTML = '';
});

describe('a page whose file cannot be loaded', () => {
  it('is loaded anew once when the app was updated, and not over and over', async () => {
    const { load, visit } = await openApp();

    serverRuns = UPDATED;
    await visit();
    await vi.waitFor(() => expect(load).toHaveBeenCalledWith('/guide?from=here'));
    expect(message()).toBeNull();

    // As after that load, when it did not help.
    await visit();

    await vi.waitFor(() => expect(message()).not.toBeNull());
    expect(load).toHaveBeenCalledOnce();
  });

  it('asks about unsaved values first, and loads nothing before "Discard changes"', async () => {
    const { load, visit } = await openApp();
    let typed: string | null = 'You changed the name of Black E.';

    TestBed.inject(UnsavedChanges).register({
      sentence: () => typed,
      lastField: () => null,
      discard: () => (typed = null),
    });
    serverRuns = UPDATED;
    await visit();
    await vi.waitFor(() => expect(question()).not.toBeNull());
    expect(load).not.toHaveBeenCalled();

    press('Discard changes');

    await vi.waitFor(() => expect(load).toHaveBeenCalledOnce());
  });

  it('still loads anew later when the owner first chose "Keep editing"', async () => {
    const { load, visit } = await openApp();
    let typed: string | null = 'You changed the name of Black E.';

    TestBed.inject(UnsavedChanges).register({ sentence: () => typed, lastField: () => null });
    serverRuns = UPDATED;
    await visit();
    await vi.waitFor(() => expect(question()).not.toBeNull());
    press('Keep editing');
    await vi.waitFor(() => expect(question()).toBeNull());
    await pause();
    expect(load).not.toHaveBeenCalled();

    // Saved meanwhile.
    typed = null;
    await visit();

    await vi.waitFor(() => expect(load).toHaveBeenCalledOnce());
    expect(message()).toBeNull();
  });

  it('lies over an open drawer and leaves what is typed there alone', async () => {
    const { load, visit } = await openApp();
    const asked = vi.fn();

    TestBed.inject(Surfaces).open(WeightDrawer, { kind: 'drawer', title: 'Spool', data: asked });
    serverRuns = null;
    await visit();

    await vi.waitFor(() => expect(message()).not.toBeNull());
    expect(document.querySelector<HTMLInputElement>('app-weight-drawer input')!.value).toBe('412');
    expect(asked).not.toHaveBeenCalled();
    expect(load).not.toHaveBeenCalled();
  });

  it.each([
    ['the routes of a destination', '/area'],
    ['a page inside them', '/nested'],
  ])('notices a failed file of %s', async (_, address) => {
    const { visit } = await openApp();

    await visit(address);

    await vi.waitFor(() => expect(message()).not.toBeNull());
  });

  it.each([
    'error loading dynamically imported module: /chunk-AAAAAAAA.js',
    'Importing a module script failed.',
    "'text/html' is not a valid JavaScript MIME type.",
  ])('does not depend on how a browser words it: %s', async (failure) => {
    const { visit } = await openApp({ failure });

    await visit();

    await vi.waitFor(() => expect(message()).not.toBeNull());
  });

  it('cannot be closed with no page behind it, and loads that page on "Try again"', async () => {
    const { load, visit } = await openApp({ startAt: null });

    await visit();
    await vi.waitFor(() => expect(message()).not.toBeNull());

    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    await pause();
    expect(message()).not.toBeNull();

    press('Try again');

    await vi.waitFor(() => expect(load).toHaveBeenCalledWith('/guide?from=here'));
  });

  it('can be closed with the X when there is a page behind it', async () => {
    const { visit } = await openApp();

    await visit();
    await vi.waitFor(() => expect(message()).not.toBeNull());

    const cross = message()!.querySelector<HTMLElement>('[aria-label="Close"]');

    expect(cross).not.toBeNull();
    cross!.click();

    await vi.waitFor(() => expect(message()).toBeNull());
  });

  it('drops the check of the server when another page opened meanwhile', async () => {
    const { load, visit } = await openApp();

    serverRuns = UPDATED;

    let answer!: (page: Response) => void;

    vi.stubGlobal('fetch', () => new Promise<Response>((resolve) => (answer = resolve)));
    await visit();
    await visit('/other');
    answer(new Response(`<script type="module" src="${UPDATED}"></script>`));
    await pause();

    expect(load).not.toHaveBeenCalled();
    expect(message()).toBeNull();
  });

  it('changes its title when the server is gone by "Try again"', async () => {
    const { visit } = await openApp();
    const titled = (title: string) => document.body.textContent!.includes(title);

    await visit();
    await vi.waitFor(() => expect(titled('This page didn’t load')).toBe(true));
    serverRuns = null;
    press('Try again');

    await vi.waitFor(() => expect(titled('Can’t reach Filamentry')).toBe(true));
    expect(titled('This page didn’t load')).toBe(false);
  });

  it('says so while the server does not answer, and loads on "Try again" once it does', async () => {
    const { load, visit } = await openApp();

    serverRuns = null;
    await visit();
    await vi.waitFor(() => expect(message()).not.toBeNull());

    press('Try again');
    await new Promise((resolve) => setTimeout(resolve));
    expect(load).not.toHaveBeenCalled();
    expect(message()).not.toBeNull();

    serverRuns = RUNNING;
    await vi.waitFor(() => {
      if (message()) {
        press('Try again');
      }

      expect(load).toHaveBeenCalledWith('/guide?from=here');
    });
  });

  it('loads nothing by itself when the app did not change', async () => {
    const { load, visit } = await openApp();

    await visit();

    await vi.waitFor(() => expect(message()).not.toBeNull());
    expect(load).not.toHaveBeenCalled();
  });

  it('stays out of it for other errors, and under "Sign in again"', async () => {
    const other = await openApp();

    await other.visit('/guarded');
    await pause();
    expect(message()).toBeNull();
    TestBed.resetTestingModule();

    const held = await openApp();
    const hold = TestBed.inject(PageHold);

    hold.keepWhen(() => true);
    hold.holdIfNeeded();
    serverRuns = UPDATED;
    await held.visit();
    await new Promise((resolve) => setTimeout(resolve, 20));

    expect(message()).toBeNull();
    expect(other.load).not.toHaveBeenCalled();
    expect(held.load).not.toHaveBeenCalled();
  });
});

describe('loading an address from the server', () => {
  const at = (href: string) => {
    const url = new URL(href);
    const location = {
      href,
      pathname: url.pathname,
      search: url.search,
      assign: vi.fn(),
      reload: vi.fn(),
    };
    const history = { state: null, replaceState: vi.fn() };

    return { location, history, window: { location, history } as unknown as Window };
  };

  it('changes the address of another page only by leaving, so staying keeps the old one', () => {
    const { location, history, window } = at('http://app.test/spools');

    loadFromServer(window, '/guide?from=here');

    expect(location.assign).toHaveBeenCalledWith('http://app.test/guide?from=here');
    expect(history.replaceState).not.toHaveBeenCalled();
  });

  it.each(['/guide', '/guide#reset'])('reloads for %s on that page', (address) => {
    const { location, window } = at('http://app.test/guide');

    loadFromServer(window, address);

    expect(location.reload).toHaveBeenCalledOnce();
    expect(location.assign).not.toHaveBeenCalled();
  });
});

describe('sign-in and setup', () => {
  it.each(['sign-in', 'setup'])('%s needs no further file', (path) => {
    const route = routes.find((candidate) => candidate.path === path)!;

    expect(route.component).toBeDefined();
    expect(route.loadComponent).toBeUndefined();
  });
});
