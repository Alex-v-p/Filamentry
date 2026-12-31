import { InteractivityChecker } from '@angular/cdk/a11y';
import { BreakpointObserver, BreakpointState } from '@angular/cdk/layout';
import { Component, Provider, Signal, computed, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Routes, provideRouter, withRouterConfig } from '@angular/router';
import { BehaviorSubject, Observable } from 'rxjs';

import { SessionState, SessionStore } from '../../../core/auth/session-store';
import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { injectSurface } from './open-surface';
import { SurfaceFrame, SurfaceMain, SurfaceOther } from './surface-frame';

/* Set-up for the tests of this folder. */

class FakeWindowWidth {
  readonly state = new BehaviorSubject<BreakpointState>({ matches: false, breakpoints: {} });

  observe(): Observable<BreakpointState> {
    return this.state;
  }
}

/** A form with one field; "changed" once something else than 356 is typed. */
@Component({
  selector: 'app-test-form',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <input class="weight" [value]="typed()" (input)="typed.set($any($event.target).value)" />
      <button type="button" class="field" aria-haspopup="listbox">Material</button>

      <button surfaceMain type="button" class="save" (click)="surface.close('saved')">Save</button>
      <button surfaceOther type="button" class="cancel" (click)="surface.requestClose()">
        Cancel
      </button>
    </app-surface-frame>
  `,
})
export class TestForm {
  readonly surface = injectSurface<unknown, string>();

  readonly typed = signal('356');

  readonly unsaved = computed(() => (this.typed() === '356' ? null : 'You haven’t saved this.'));
}

@Component({
  selector: 'app-test-text',
  imports: [SurfaceFrame, SurfaceMain],
  template: `
    <app-surface-frame>
      <p>Only text</p>
      <button surfaceMain type="button" class="main">Go on</button>
    </app-surface-frame>
  `,
})
export class TestText {}

interface SetUpOptions {
  phone?: boolean;
  routes?: Routes;
  session?: Signal<SessionState>;
  providers?: Provider[];
}

export async function setUpSurfaces(options: SetUpOptions = {}) {
  const width = new FakeWindowWidth();

  width.state.next({ matches: options.phone ?? false, breakpoints: {} });

  TestBed.configureTestingModule({
    providers: [
      // As in app.config.ts.
      provideRouter(
        options.routes ?? [],
        withRouterConfig({ canceledNavigationResolution: 'computed' }),
      ),
      { provide: SessionStore, useValue: { state: options.session ?? signal('signed_in') } },
      { provide: BreakpointObserver, useValue: width },
      ...(options.providers ?? []),
    ],
  });

  // The test browser has no layout, so everything would count as hidden.
  TestBed.inject(InteractivityChecker).isVisible = () => true;

  const page = document.createElement('main');

  page.innerHTML = `
    <h1>Library</h1>
    <button id="before">Before</button>
    <button id="opener"><span id="opener-text">Open</span></button>
    <button id="after">After</button>
  `;
  document.body.append(page);

  return {
    page,
    opener: page.querySelector<HTMLElement>('#opener')!,
    setPhone: async (matches: boolean) => {
      width.state.next({ matches, breakpoints: {} });
      await settle();
    },
  };
}

export function cleanUpPage(): void {
  forgetKeptSaves();
  document.querySelectorAll('main, nav').forEach((element) => element.remove());
}

/** Lets rendering, promises and the browser history catch up. */
export async function settle(): Promise<void> {
  for (let round = 0; round < 4; round += 1) {
    TestBed.tick();
    await new Promise((resolve) => setTimeout(resolve));
  }
}

export function press(key: string, init: KeyboardEventInit = {}): KeyboardEvent {
  const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...init });

  (document.activeElement ?? document.body).dispatchEvent(event);

  return event;
}

/** What is open now, from back to front. */
export function openPanes(): HTMLElement[] {
  return [...document.querySelectorAll<HTMLElement>('.cdk-overlay-pane')].filter(
    (pane) => !pane.closest('[data-above-surfaces]'),
  );
}

export function find(selector: string): HTMLElement {
  const element = document.querySelector<HTMLElement>(selector);

  if (!element) {
    throw new Error(`Nothing on the page matches ${selector}`);
  }

  return element;
}

/** For lists: the text of the element with the focus, or the one that a search points at. */
export function activeText(): string {
  const focused = document.activeElement;
  const pointedAt = focused?.getAttribute('aria-activedescendant');
  const element = pointedAt ? document.getElementById(pointedAt) : focused;

  return element?.textContent?.trim() ?? '';
}
