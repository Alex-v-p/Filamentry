import { Location } from '@angular/common';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { SurfaceKind } from './surface-types';
import { TestForm, cleanUpPage, find, openPanes, setUpSurfaces, settle } from './surface-testing';
import { Surfaces } from './surfaces';

@Component({ selector: 'app-test-page', template: '' })
class TestPage {}

async function onLibrary(setUp: { phone?: boolean; url?: string } = {}) {
  const page = await setUpSurfaces({
    ...setUp,
    routes: ['', 'library', 'spools'].map((path) => ({
      path,
      pathMatch: 'full',
      component: TestPage,
    })),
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
