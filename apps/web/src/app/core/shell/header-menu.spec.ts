import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { provideRouter } from '@angular/router';

import { SessionStore } from '../auth/session-store';
import { HeaderMenu } from './header-menu';
import { BACKGROUND_JOBS, BackgroundJob } from './shell-sources';

describe('HeaderMenu', () => {
  async function render(jobs: BackgroundJob[], authEnabled = true) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideRouter([]),
        { provide: BACKGROUND_JOBS, useValue: { running: signal(jobs) } },
        {
          provide: SessionStore,
          useValue: { session: signal({ auth_enabled: authEnabled }) },
        },
      ],
    });

    const fixture = TestBed.createComponent(HeaderMenu);

    await fixture.whenStable();

    return fixture.nativeElement as HTMLElement;
  }

  /** Where `cdkTrapFocus` in the surface puts the focus on opening. */
  function firstFocus(menu: HTMLElement): Element[] {
    return Array.from(menu.querySelectorAll('[cdkFocusInitial], [cdkfocusinitial]'));
  }

  it('opens on the running job, which is the first item then', async () => {
    const job = { label: 'Reading files', percent: 62, path: '/folders', pageName: 'Folders' };
    const menu = await render([job]);

    expect(firstFocus(menu)).toEqual([menu.querySelector('[role="menuitem"]')]);
  });

  it('opens on the first entry without a job', async () => {
    const menu = await render([]);

    expect(firstFocus(menu)).toEqual([menu.querySelector('[role="menuitem"]')]);
  });

  it('offers no sign-out while sign-in is turned off', async () => {
    const menu = await render([], false);

    expect(menu.querySelectorAll('button[role="menuitem"]')).toHaveLength(1);
  });
});
