import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withNavigationErrorHandler } from '@angular/router';

import { routes } from '../app.routes';
import { UnsavedChanges } from '../shared/ui/surface/leave-page';
import { PageHold } from './auth/page-hold';
import { LOAD_ADDRESS, handlePageLoadFailure } from './page-load-failure';

@Component({ template: '' })
class Empty {}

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

/** An app on `/`, where the file of every other page fails to load. */
async function openApp(failure = FILE_GONE) {
  const load = vi.fn();

  TestBed.configureTestingModule({
    providers: [
      provideRouter(
        [
          { path: '', component: Empty },
          { path: 'guide', loadComponent: () => Promise.reject(new TypeError(failure)) },
        ],
        withNavigationErrorHandler(handlePageLoadFailure),
      ),
      { provide: LOAD_ADDRESS, useValue: load },
    ],
  });

  const router = TestBed.inject(Router);

  await router.navigateByUrl('/');

  const visit = () => router.navigateByUrl('/guide?from=here').catch(() => undefined);

  return { load, visit };
}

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

  it.each([
    ['Discard changes', 1],
    ['Keep editing', 0],
  ])('asks about unsaved values first: %s', async (answer, loads) => {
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

    press(answer);

    await vi.waitFor(() => expect(question()).toBeNull());
    await vi.waitFor(() => expect(load).toHaveBeenCalledTimes(loads));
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
    const other = await openApp('Something else broke');

    await other.visit();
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

describe('sign-in and setup', () => {
  it.each(['sign-in', 'setup'])('%s needs no further file', (path) => {
    const route = routes.find((candidate) => candidate.path === path)!;

    expect(route.component).toBeDefined();
    expect(route.loadComponent).toBeUndefined();
  });
});
