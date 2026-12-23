import { Location } from '@angular/common';
import { provideLocationMocks } from '@angular/common/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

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
