import { Location } from '@angular/common';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { UnsavedChanges, leavePageGuard } from './leave-page';
import { SurfaceHistory } from './surface-history';
import { SurfaceKind } from './surface-types';
import { TestForm, cleanUpPage, find, openPanes, setUpSurfaces, settle } from './surface-testing';
import { Surfaces } from './surfaces';

@Component({ selector: 'app-test-page', template: '' })
class TestPage {}

async function onLibrary(setUp: { phone?: boolean; url?: string } = {}) {
  const page = await setUpSurfaces({
    ...setUp,
    routes: [
      ...['', 'library', 'spools', 'settings'].map((path) => ({
        path,
        pathMatch: 'full' as const,
        component: TestPage,
      })),
      { path: 'missing', loadComponent: () => Promise.reject(new Error('The server is offline')) },
      {
        path: 'slow',
        component: TestPage,
        canActivate: [() => new Promise<boolean>(() => undefined)],
      },
    ],
  });
  const router = TestBed.inject(Router);
  const location = TestBed.inject(Location);
  const surfaces = TestBed.inject(Surfaces);

  router.initialNavigation();
  await router.navigateByUrl('/spools');
  await router.navigateByUrl(setUp.url ?? '/library');

  const back = async () => {
    location.back();
    await settle();
  };

  const open = async (kind: SurfaceKind, address?: Record<string, string>) => {
    const ref = surfaces.open(TestForm, { kind, title: 'Test', origin: page.opener, address });

    await settle();

    return ref;
  };

  return { ...page, router, location, surfaces, back, open };
}

afterEach(cleanUpPage);

describe('Back', () => {
  it.each<SurfaceKind>(['menu', 'popover', 'list', 'dialog', 'drawer'])(
    'closes a %s on a phone and stays on the page',
    async (kind) => {
      const { open, back, location, opener } = await onLibrary({ phone: true });

      await open(kind);
      await back();

      expect(openPanes()).toHaveLength(0);
      expect(location.path()).toBe('/library');
      expect(document.activeElement).toBe(opener);

      await back();
      expect(location.path()).toBe('/spools');
    },
  );

  it('closes a drawer on a wide window, and other surfaces go with their page', async () => {
    const { open, back, location } = await onLibrary();

    await open('drawer');
    await back();
    expect(openPanes()).toHaveLength(0);
    expect(location.path()).toBe('/library');

    await open('dialog');
    await back();
    expect(openPanes()).toHaveLength(0);
    expect(location.path()).toBe('/spools');
  });

  it('keeps the browser from scrolling by itself on the way back from a drawer', async () => {
    const { open } = await onLibrary();

    window.history.scrollRestoration = 'auto';
    await open('drawer');

    // It noted the locked page as "at the top" and would go there.
    expect(window.history.scrollRestoration).toBe('manual');
  });

  it('closes a list before the drawer under it', async () => {
    const { open, back, surfaces } = await onLibrary({ phone: true });

    await open('drawer');
    surfaces.open(TestForm, { kind: 'list', title: 'Material', origin: find('.field') });
    await settle();

    await back();
    expect(openPanes()).toHaveLength(1);

    await back();
    expect(openPanes()).toHaveLength(0);
  });

  it('asks when there are changes, and asks again the next time', async () => {
    const { open, back, location } = await onLibrary({ phone: true });

    await open('drawer');

    const field = find('.weight') as HTMLInputElement;

    field.value = '360';
    field.dispatchEvent(new Event('input'));
    await settle();

    await back();
    expect(document.activeElement).toBe(find('[data-surface-keep]'));

    find('[data-surface-keep]').click();
    await settle();
    await back();

    expect(find('[data-surface-keep]')).toBeTruthy();
    expect(location.path()).toBe('/library');
  });

  it('does nothing while saving', async () => {
    const { open, back, location } = await onLibrary({ phone: true });
    const ref = await open('dialog');

    ref.setSaving(true);
    await back();

    expect(openPanes()).toHaveLength(1);
    expect(location.path()).toBe('/library');
  });

  it('leads to the page before after the surface was closed in another way', async () => {
    const { open, back, location } = await onLibrary({ phone: true });
    const ref = await open('dialog');

    ref.close();
    await ref.closed;
    await back();

    expect(location.path()).toBe('/spools');
  });

  it('needs one step when one surface took the place of another', async () => {
    const { open, back, location } = await onLibrary({ phone: true });

    await open('menu');
    await open('dialog');
    await back();
    expect(openPanes()).toHaveLength(0);

    await back();
    expect(location.path()).toBe('/spools');
  });

  it('leads back to the page after a link inside a surface', async () => {
    const { open, back, router, location } = await onLibrary({ phone: true });

    await open('drawer');
    await router.navigateByUrl('/spools');
    await settle();
    expect(openPanes()).toHaveLength(0);

    await back();
    expect(location.path()).toBe('/library');
    await back();
    expect(location.path()).toBe('/spools');
  });

  it('leads back to the page after a link in a list on top of a drawer', async () => {
    const { open, back, router, location, surfaces } = await onLibrary({ phone: true });

    await open('drawer', { weigh: '12' });
    surfaces.open(TestForm, { kind: 'list', title: 'Material', origin: find('.field') });
    await settle();
    void router.navigateByUrl('/settings');
    await settle();
    await settle();
    expect(openPanes()).toHaveLength(0);
    expect(location.path()).toBe('/settings');

    await back();
    expect(location.path()).toBe('/library');
    await back();
    expect(location.path()).toBe('/spools');
  });

  it('leads back to the page after a link in a sheet while selecting', async () => {
    const { open, back, router, location } = await onLibrary({ phone: true });
    const release = TestBed.inject(SurfaceHistory).hold(() => undefined);

    await open('dialog');
    void router.navigateByUrl('/settings');
    await settle();
    release();
    await settle();
    expect(location.path()).toBe('/settings');

    await back();
    expect(location.path()).toBe('/library');
    await back();
    expect(location.path()).toBe('/spools');
  });

  it('goes to the last link when two are followed at once', async () => {
    const { open, back, router, location, surfaces } = await onLibrary({ phone: true });

    await open('drawer');
    surfaces.open(TestForm, { kind: 'list', title: 'Material', origin: find('.field') });
    await settle();
    void router.navigateByUrl('/');
    void router.navigateByUrl('/settings');
    await settle();
    await settle();
    expect(location.path()).toBe('/settings');

    await back();
    expect(location.path()).toBe('/library');
  });

  it('closes the surface while the page of a link is still loading', async () => {
    const { open, back, router, location } = await onLibrary({ phone: true });

    await open('drawer');
    void router.navigateByUrl('/slow');
    await settle();
    await back();
    expect(openPanes()).toHaveLength(0);
    expect(location.path()).toBe('/library');

    await back();
    expect(location.path()).toBe('/spools');
  });

  it('works right away after a Back that another navigation overtook', async () => {
    const { open, back, router, location } = await onLibrary({ phone: true });

    router.resetConfig(
      router.config.map((route) =>
        route.path === 'spools'
          ? {
              path: 'spools',
              canActivate: [() => new Promise<boolean>(() => undefined)],
              component: TestPage,
            }
          : route,
      ),
    );
    await back();

    // Waiting for a step that never comes would stop this navigation and start it again.
    await expect(router.navigateByUrl('/settings')).resolves.toBe(true);
    await settle();
    await open('drawer');
    await back();

    expect(openPanes()).toHaveLength(0);
    expect(location.path()).toBe('/settings');
  });
});

describe('a page that fails to load', () => {
  it('leaves the owner on the page when the surface has closed', async () => {
    const { open, back, router, location } = await onLibrary({ phone: true });
    const ref = await open('drawer');

    ref.close();
    await expect(router.navigateByUrl('/missing')).rejects.toThrow();
    await settle();
    expect(location.path()).toBe('/library');

    await back();
    expect(location.path()).toBe('/spools');
  });

  it('leaves an open surface as it is', async () => {
    const { open, back, router, location } = await onLibrary({ phone: true });

    await open('drawer');
    await expect(router.navigateByUrl('/missing')).rejects.toThrow();
    await settle();
    expect(openPanes()).toHaveLength(1);
    expect(location.path()).toBe('/library');

    await back();
    expect(openPanes()).toHaveLength(0);
    expect(location.path()).toBe('/library');

    await back();
    expect(location.path()).toBe('/spools');
  });
});

describe('in a browser that reports its steps late, as real ones do', () => {
  async function onSlowLibrary() {
    const page = await onLibrary({ phone: true });
    const { location } = page;
    const go = location.historyGo.bind(location);

    vi.spyOn(location, 'historyGo').mockImplementation((steps) => {
      setTimeout(() => go(steps), 15);
    });

    const wait = async () => {
      await new Promise((resolve) => setTimeout(resolve, 60));
      await settle();
    };

    return { ...page, wait };
  }

  it('leaves no dead step behind after a link in a list on top of a drawer', async () => {
    const { open, back, router, location, surfaces, wait } = await onSlowLibrary();

    await open('drawer', { weigh: '12' });
    surfaces.open(TestForm, { kind: 'list', title: 'Material', origin: find('.field') });
    await settle();
    void router.navigateByUrl('/settings');
    await wait();
    expect(location.path()).toBe('/settings');

    await back();
    expect(location.path()).toBe('/library');
    await back();
    expect(location.path()).toBe('/spools');
  });

  it('keeps an open drawer and its page when going back two steps is refused', async () => {
    const { open, back, router, location, wait } = await onSlowLibrary();

    router.resetConfig(
      router.config.map((route) =>
        route.path === 'spools'
          ? { path: 'spools', canActivate: [() => false], component: TestPage }
          : route,
      ),
    );
    await open('drawer');
    location.historyGo(-2);
    await wait();
    await wait();
    expect(openPanes()).toHaveLength(1);
    expect(location.path()).toBe('/library');

    await back();
    await wait();
    expect(openPanes()).toHaveLength(0);
    expect(location.path()).toBe('/library');
  });
});

describe('the address of a drawer', () => {
  const weigh = { weigh: '12' };

  it('stands in the address while it is open, next to the filters', async () => {
    const { open, location } = await onLibrary({ url: '/library?material=petg' });
    const ref = await open('drawer', weigh);

    expect(location.path()).toBe('/library?material=petg&weigh=12');

    ref.close();
    await ref.closed;
    expect(location.path()).toBe('/library?material=petg');
  });

  it('opened from a link, Back closes it to its page and not out of the app', async () => {
    const { open, back, location } = await onLibrary({ url: '/library?weigh=12' });

    await open('drawer', weigh);
    expect(location.path()).toBe('/library?weigh=12');

    await back();
    expect(openPanes()).toHaveLength(0);
    expect(location.path()).toBe('/library');
  });

  it('stays when a pick list opens inside it', async () => {
    const { open, surfaces, location } = await onLibrary({ phone: true });

    await open('drawer', weigh);
    surfaces.open(TestForm, { kind: 'list', title: 'Material', origin: find('.field') });
    await settle();

    expect(location.path()).toBe('/library?weigh=12');
  });
});

describe('a step that belongs to closing', () => {
  it('lets what is opened on "closed" live through the address change', async () => {
    const { open, router, surfaces } = await onLibrary();
    const drawer = await open('drawer');

    drawer.beforeClosed(async () => {
      await router.navigateByUrl('/settings');
    });
    void drawer.closed.then(() => surfaces.open(TestForm, { kind: 'dialog', title: 'Next' }));

    drawer.close();
    await settle();

    expect(router.url).toBe('/settings');
    expect(openPanes()).toHaveLength(1);
  });

  it('keeps a surface that took the place of one whose address is left', async () => {
    const { open, router } = await onLibrary();
    const drawer = await open('drawer');

    drawer.beforeClosed(async () => {
      await router.navigateByUrl('/settings');
    });

    const next = await open('dialog');

    await settle();

    expect(router.url).toBe('/settings');
    expect(next.isOpen()).toBe(true);

    // From then on it belongs to that page.
    await router.navigateByUrl('/spools');
    await settle();

    expect(next.isOpen()).toBe(false);
  });

  it('drops a surface that was closed while it waited for the address', async () => {
    const { open, router, surfaces } = await onLibrary();
    const drawer = await open('drawer');

    drawer.beforeClosed(async () => {
      await router.navigateByUrl('/settings');
    });
    surfaces.open(TestForm, { kind: 'dialog', title: 'Next' }).close();
    await settle();
    await settle();

    expect(router.url).toBe('/settings');
    expect(openPanes()).toHaveLength(0);
  });

  it('still asks on a page with changes when the step leaves that page', async () => {
    const { open, router } = await onLibrary();
    const drawer = await open('drawer');
    const changes = TestBed.inject(UnsavedChanges);

    changes.register({ sentence: () => 'You changed the time.', lastField: () => null });
    TestBed.inject(Router).config.find(({ path }) => path === 'library')!.canDeactivate = [
      leavePageGuard,
    ];
    drawer.beforeClosed(async () => {
      await router.navigateByUrl('/settings');
    });
    drawer.close();
    await settle();

    expect(openPanes()).toHaveLength(1);
    expect(openPanes()[0].textContent).toContain('You changed the time.');
  });

  it('counts as closed when a step fails, and the other steps still run', async () => {
    const { open } = await onLibrary();
    const drawer = await open('drawer');
    const reported = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const failure = new Error('No such page');
    const second = vi.fn(() => Promise.resolve());

    drawer.beforeClosed(() => Promise.reject(failure));
    drawer.beforeClosed(second);
    drawer.close();

    await expect(drawer.closed).resolves.toBeUndefined();
    expect(second).toHaveBeenCalled();
    expect(reported).toHaveBeenCalledWith(failure);
    reported.mockRestore();
  });
});
