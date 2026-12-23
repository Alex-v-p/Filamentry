import { Location } from '@angular/common';
import { provideLocationMocks } from '@angular/common/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { Router, RouterOutlet, provideRouter } from '@angular/router';

import { createSelection } from './selection';
import { SelectionBar } from './selection-bar';

@Component({ template: '' })
class Page {}

@Component({
  imports: [SelectionBar],
  template: `
    @if (selection.selecting()) {
      <app-selection-bar label="Selected models" form="phone" [selection]="selection" />
    }
  `,
})
class Host {
  readonly selection = createSelection();
}

@Component({ imports: [RouterOutlet], template: '<router-outlet />' })
class App {}

/** The bar inside a routed page, so that navigating away destroys it. */
async function setupRouted() {
  TestBed.configureTestingModule({
    providers: [
      provideRouter([
        { path: 'library', component: Host },
        { path: 'model', component: Page },
        { path: 'blocked', component: Page, canActivate: [() => false] },
      ]),
      provideLocationMocks(),
    ],
  });

  const router = TestBed.inject(Router);
  const location = TestBed.inject(Location);
  const fixture = TestBed.createComponent(App);

  router.initialNavigation();
  await router.navigateByUrl('/library');
  await fixture.whenStable();

  const host = fixture.debugElement.query(By.directive(Host)).componentInstance as Host;

  host.selection.start();
  await fixture.whenStable();

  const open = async (url: string) => {
    await router.navigateByUrl(url);
    await fixture.whenStable();
  };
  const back = async () => {
    location.back();
    await fixture.whenStable();
  };

  return { location, selection: host.selection, open, back };
}

async function setup() {
  TestBed.configureTestingModule({
    providers: [provideRouter([{ path: 'library', component: Page }]), provideLocationMocks()],
  });

  const router = TestBed.inject(Router);
  const location = TestBed.inject(Location);

  router.initialNavigation();
  await router.navigateByUrl('/library');

  const fixture = TestBed.createComponent(Host);
  const { selection } = fixture.componentInstance;

  const select = async () => {
    selection.start();
    selection.selectAll(['comb', 'hook']);
    await fixture.whenStable();
  };
  const escape = () =>
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', cancelable: true }));
  const back = async () => {
    location.back();
    await fixture.whenStable();
  };

  await select();

  return { fixture, router, location, selection, select, escape, back };
}

describe('SelectionBar', () => {
  afterEach(() => document.body.replaceChildren());

  it('lets Back end selecting and stay on the page', async () => {
    const { location, selection, back } = await setup();

    await back();

    expect(selection.selecting()).toBe(false);
    expect(location.path()).toBe('/library');
  });

  it('gives its history entry up when selecting ends another way', async () => {
    const { location, selection, escape, fixture } = await setup();

    escape();
    await fixture.whenStable();

    expect(selection.selecting()).toBe(false);
    expect(location.getState()).not.toMatchObject({ selectionStep: true });
  });

  it('still ends on Back first after a change of page', async () => {
    const { router, location, selection, back, fixture } = await setup();

    await router.navigateByUrl('/library?page=2');
    await fixture.whenStable();
    await back();

    expect(selection.selecting()).toBe(false);
    expect(location.path()).toBe('/library?page=2');
  });

  it('returns to the list with one Back after leaving while selecting', async () => {
    const { location, open, back } = await setupRouted();

    await open('/model');
    expect(location.path()).toBe('/model');

    await back();
    expect(location.path()).toBe('/library');
  });

  it('leaves no extra entry when a blocked navigation comes before leaving', async () => {
    const { location, selection, open, back } = await setupRouted();

    await open('/blocked');
    expect(selection.selecting()).toBe(true);
    expect(location.getState()).toMatchObject({ selectionStep: true });

    await open('/model');
    await back();

    expect(location.path()).toBe('/library');
    expect(location.getState()).not.toMatchObject({ selectionStep: true });
  });

  it('keeps the selection for Escape with a toast showing, unless the toast has focus', async () => {
    const { selection, escape } = await setup();

    document.body.insertAdjacentHTML(
      'beforeend',
      '<div data-above-surfaces><div class="cdk-overlay-pane"><button></button></div></div>',
    );
    document.body.querySelector<HTMLElement>('[data-above-surfaces] button')!.focus();
    escape();
    expect(selection.selecting()).toBe(true);

    (document.activeElement as HTMLElement).blur();
    escape();
    expect(selection.selecting()).toBe(false);
  });
});
