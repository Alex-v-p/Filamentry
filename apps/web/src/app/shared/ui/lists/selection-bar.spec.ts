import { Location } from '@angular/common';
import { provideLocationMocks } from '@angular/common/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { Router, RouterOutlet, Routes, provideRouter, withRouterConfig } from '@angular/router';

import { Button } from '../button/button';
import { Surfaces } from '../surface';
import { ListToolbar } from './list-toolbar';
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

@Component({
  imports: [SelectionBar],
  template: `
    <main>
      <button type="button" class="opener" (click)="selection.start()">Select</button>

      @if (selection.selecting()) {
        <app-selection-bar label="Selected models" form="floating" [selection]="selection" />
      }
    </main>
  `,
})
class PageWithBar {
  readonly selection = createSelection();
}

describe('the focus after selecting', () => {
  it('goes back to where it came from, not to the page body', async () => {
    const fixture = TestBed.createComponent(PageWithBar);

    document.body.append(fixture.nativeElement);
    fixture.componentInstance.selection.start();
    fixture.detectChanges();

    const element = fixture.nativeElement as HTMLElement;
    const opener = element.querySelector<HTMLElement>('.opener')!;

    opener.focus();
    element.querySelector<HTMLElement>('[aria-label="Stop selecting"]')!.focus();
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    await fixture.whenStable();

    expect(document.activeElement).toBe(opener);
    element.remove();
  });
});

@Component({ imports: [RouterOutlet], template: '<router-outlet />' })
class App {}

/** As in app.config.ts. */
const provideAppRouter = (routes: Routes) =>
  provideRouter(routes, withRouterConfig({ canceledNavigationResolution: 'computed' }));

/** The history follows a moment after the page. */
async function settle(): Promise<void> {
  for (let round = 0; round < 3; round += 1) {
    TestBed.tick();
    await new Promise((resolve) => setTimeout(resolve));
  }
}

/** Whether the browser stands on the extra step that Back gives up first. */
const isOnExtraStep = (location: Location) =>
  !!(location.getState() as { surfaceDepth?: number } | null)?.surfaceDepth;

/** The bar inside a routed page, so that navigating away destroys it. */
async function setupRouted() {
  TestBed.configureTestingModule({
    providers: [
      provideAppRouter([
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
  await settle();

  const host = fixture.debugElement.query(By.directive(Host)).componentInstance as Host;

  host.selection.start();
  await settle();

  const open = async (url: string) => {
    await router.navigateByUrl(url);
    await settle();
  };
  const back = async () => {
    location.back();
    await settle();
  };

  return { location, selection: host.selection, open, back };
}

async function setup() {
  TestBed.configureTestingModule({
    providers: [provideAppRouter([{ path: 'library', component: Page }]), provideLocationMocks()],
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
    await settle();
  };
  const escape = () =>
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', cancelable: true }));
  const back = async () => {
    location.back();
    await settle();
  };

  await select();

  return { router, location, selection, select, escape, back };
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
    const { location, selection, escape } = await setup();

    escape();
    await settle();

    expect(selection.selecting()).toBe(false);
    expect(isOnExtraStep(location)).toBe(false);
  });

  it('still ends on Back first after a change of page', async () => {
    const { router, location, selection, back } = await setup();

    await router.navigateByUrl('/library?page=2');
    await settle();
    await back();

    expect(selection.selecting()).toBe(false);
    expect(location.path()).toBe('/library?page=2');
  });

  it('goes back past a sheet and the selection when a bulk action ends both', async () => {
    const { location, router, selection, back } = await setup();
    const surfaces = TestBed.inject(Surfaces);

    await router.navigateByUrl('/library?page=2');
    await settle();

    const sheet = surfaces.open(Page, { kind: 'drawer', title: 'Actions' });

    await settle();
    selection.end();
    sheet.close();
    await settle();
    expect(isOnExtraStep(location)).toBe(false);

    await back();
    expect(location.path()).toBe('/library');
  });

  it('closes a sheet before it ends selecting', async () => {
    const { location, selection, back } = await setup();

    TestBed.inject(Surfaces).open(Page, { kind: 'drawer', title: 'Actions' });
    await settle();

    await back();
    expect(document.querySelector('.cdk-overlay-pane')).toBeNull();
    expect(selection.selecting()).toBe(true);

    await back();
    expect(selection.selecting()).toBe(false);
    expect(location.path()).toBe('/library');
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
    expect(isOnExtraStep(location)).toBe(true);

    await open('/model');
    await back();

    expect(location.path()).toBe('/library');
    expect(isOnExtraStep(location)).toBe(false);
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

describe('SelectionBar with nothing selected', () => {
  @Component({
    imports: [SelectionBar],
    template: `
      <app-selection-bar label="Selected models" form="desktop" [selection]="selection">
        <button type="button" id="archive" (click)="archived = archived + 1">Archive</button>
      </app-selection-bar>

      <app-selection-bar
        label="On a phone"
        form="phone"
        [docked]="false"
        [selection]="selection"
        (actions)="opened = opened + 1"
      />
    `,
  })
  class EmptyHost {
    readonly selection = createSelection();

    archived = 0;

    opened = 0;
  }

  it('keeps the actions, unavailable, until something is selected', async () => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });

    const fixture = TestBed.createComponent(EmptyHost);
    const host = fixture.componentInstance;
    const page = fixture.nativeElement as HTMLElement;

    host.selection.start();
    await fixture.whenStable();

    const archive = page.querySelector<HTMLButtonElement>('#archive')!;
    const actions = [...page.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'Actions',
    )!;

    for (const button of [archive, actions]) {
      expect(button.getAttribute('aria-disabled')).toBe('true');
      expect(button.disabled).toBe(false);
      expect(
        page.querySelector(`#${button.getAttribute('aria-describedby')}`)?.textContent,
      ).toBeTruthy();
      button.click();
    }

    expect([host.archived, host.opened]).toEqual([0, 0]);

    host.selection.setPage(['comb'], true);
    await fixture.whenStable();
    archive.click();
    actions.click();

    expect(archive.getAttribute('aria-disabled')).toBeNull();
    expect([host.archived, host.opened]).toEqual([1, 1]);
  });

  @Component({
    imports: [Button, ListToolbar, SelectionBar],
    template: `
      <app-selection-bar label="Selected models" form="desktop" [selection]="selection">
        <button appButton id="in-bar" [unavailable]="fitsNone()" reasonId="why">Archive</button>
      </app-selection-bar>

      <app-list-toolbar label="Selected models" form="desktop" [selection]="selection">
        <button
          appButton
          bulkActions
          id="in-toolbar"
          [unavailable]="fitsNone()"
          reasonId="why"
          (click)="archived = archived + 1"
        >
          Archive
        </button>
      </app-list-toolbar>

      <p id="why">Already archived</p>
    `,
  })
  class UnfitHost {
    readonly selection = createSelection();

    // The action fits none of what gets ticked.
    readonly fitsNone = () => this.selection.count() > 0;

    archived = 0;
  }

  it('keeps an action that fits nothing unavailable, with its own reason', async () => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });

    const fixture = TestBed.createComponent(UnfitHost);
    const host = fixture.componentInstance;
    const page = fixture.nativeElement as HTMLElement;

    host.selection.start();
    await fixture.whenStable();

    const actions = ['#in-bar', '#in-toolbar'].map((id) =>
      page.querySelector<HTMLButtonElement>(id)!,
    );
    const reasonOf = (button: HTMLButtonElement) =>
      page.querySelector(`#${button.getAttribute('aria-describedby')}`)?.textContent?.trim();

    for (const button of actions) {
      expect(button.getAttribute('aria-disabled')).toBe('true');
      expect(reasonOf(button)).toBe('Select something first');
      button.click();
    }

    host.selection.setPage(['comb'], true);
    await fixture.whenStable();

    for (const button of actions) {
      expect(button.getAttribute('aria-disabled')).toBe('true');
      expect(reasonOf(button)).toBe('Already archived');
      button.click();
    }

    expect(host.archived).toBe(0);
  });
});
