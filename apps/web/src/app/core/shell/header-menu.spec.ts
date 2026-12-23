import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { Surfaces } from '../../shared/ui/surface';
import { SessionStore } from '../auth/session-store';
import { HeaderMenu } from './header-menu';
import { BACKGROUND_JOBS, BackgroundJob, SURFACE_OPENER } from './shell-sources';

describe('HeaderMenu', () => {
  async function render(jobs: BackgroundJob[], authEnabled = true) {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        { provide: SURFACE_OPENER, useExisting: Surfaces },
        { provide: BACKGROUND_JOBS, useValue: { running: signal(jobs) } },
        {
          provide: SessionStore,
          useValue: {
            session: signal({ auth_enabled: authEnabled }),
            state: signal('signed_in'),
          },
        },
      ],
    });

    const opener = document.body.appendChild(document.createElement('button'));

    opener.setAttribute('aria-haspopup', 'menu');
    TestBed.inject(Surfaces).open(HeaderMenu, { kind: 'menu', title: 'More', origin: opener });
    await settle();

    return document.querySelector<HTMLElement>('app-header-menu')!;
  }

  async function settle(): Promise<void> {
    TestBed.tick();
    await new Promise((resolve) => setTimeout(resolve, 10));
    TestBed.tick();
  }

  afterEach(() => {
    TestBed.resetTestingModule();
    document.body.replaceChildren();
  });

  it('opens on the running job, which is the first item then', async () => {
    const job = { label: 'Reading files', percent: 62, path: '/folders', pageName: 'Folders' };
    const menu = await render([job]);

    expect(document.activeElement).toBe(menu.querySelector('[role="menuitem"]'));
    expect(document.activeElement?.textContent).toContain('Reading files, 62 %');
  });

  it('opens on the first entry without a job', async () => {
    const menu = await render([]);

    expect(document.activeElement).toBe(menu.querySelector('[role="menuitem"]'));
  });

  it('opens the shortcuts in the place of the menu', async () => {
    const menu = await render([]);

    [...menu.querySelectorAll<HTMLElement>('button[role="menuitem"]')][0].click();
    await settle();

    expect(document.querySelector('app-header-menu')).toBeNull();
    expect(document.querySelector('app-shortcuts-dialog')).not.toBeNull();
  });

  it('offers no sign-out while sign-in is turned off', async () => {
    const menu = await render([], false);

    expect(menu.querySelectorAll('button[role="menuitem"]')).toHaveLength(1);
  });
});
