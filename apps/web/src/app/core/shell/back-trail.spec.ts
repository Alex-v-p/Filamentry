import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Location } from '@angular/common';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { BackTrail } from './back-trail';
import type { PageInfo } from './page-info';
import { PhoneTopBar } from './phone-top-bar';

@Component({ selector: 'app-test-page', template: '' })
class Page {}

const ALERTS: PageInfo = { title: 'Alerts', kind: 'inside', up: '/', alsoUp: 'any' };

const ARCHIVE: PageInfo = {
  title: 'Archived models',
  kind: 'inside',
  up: '/more',
  alsoUp: ['/collections'],
};

async function setUp() {
  TestBed.configureTestingModule({ providers: [provideRouter([{ path: '**', component: Page }])] });

  const harness = await RouterTestingHarness.create('/');
  const trail = TestBed.inject(BackTrail);

  const router = TestBed.inject(Router);
  const target = (page: PageInfo) => router.serializeUrl(trail.target(page));

  return { target, go: (url: string) => harness.navigateByUrl(url) };
}

describe('BackTrail', () => {
  it('leads to the first page above when the page was opened directly', async () => {
    const { target } = await setUp();

    expect(target(ALERTS)).toBe('/');
  });

  it('leads to the page you came from, also after visiting a page below', async () => {
    const { target, go } = await setUp();

    await go('/filament?sort=name');
    await go('/alerts');

    expect(target(ALERTS)).toBe('/filament?sort=name');

    await go('/alerts/12');
    await go('/alerts');

    expect(target(ALERTS)).toBe('/filament?sort=name');
  });

  it('takes only a page above for a page with a fixed set of them', async () => {
    const { target, go } = await setUp();

    await go('/collections');
    await go('/archive');

    expect(target(ARCHIVE)).toBe('/collections');

    await go('/models/1');
    await go('/archive');

    expect(target(ARCHIVE)).toBe('/more');
  });

  it('takes the arrow of the phone bar back to a filtered address', async () => {
    const { go } = await setUp();

    await go('/filament?material=PLA');
    await go('/alerts');

    const bar = TestBed.createComponent(PhoneTopBar);

    bar.componentRef.setInput('page', ALERTS);
    bar.componentRef.setInput('alerts', 0);
    await bar.whenStable();
    (bar.nativeElement as HTMLElement).querySelector<HTMLElement>('a[aria-label="Back"]')!.click();
    await bar.whenStable();

    expect(TestBed.inject(Location).path()).toBe('/filament?material=PLA');
  });
});
