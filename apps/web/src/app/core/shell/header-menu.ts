import { Component, computed, inject } from '@angular/core';

import { Menu, MenuEntry, SurfaceFrame, injectSurface } from '../../shared/ui/surface';
import { jobLine } from './job-line';
import { KeyboardShortcuts } from './keyboard-shortcuts';
import { MENU_ENTRIES } from './menu-entries';
import { ARCHIVED_COUNT, BACKGROUND_JOBS } from './shell-sources';
import { SignOut } from './sign-out';

/** The header menu (boards P15.5 and P9.10). Content of a `menu` surface. */
@Component({
  selector: 'app-header-menu',
  imports: [Menu, SurfaceFrame],
  template: `
    <app-surface-frame>
      <app-menu [title]="surface.title" [entries]="entries()" />
    </app-surface-frame>
  `,
})
export class HeaderMenu {
  protected readonly surface = injectSurface();

  private readonly jobs = inject(BACKGROUND_JOBS);

  private readonly shortcuts = inject(KeyboardShortcuts);

  private readonly signingOut = inject(SignOut);

  private readonly archived = inject(ARCHIVED_COUNT).count;

  /** Reads signals: the progress of a job goes on while the menu is open. */
  protected readonly entries = computed<readonly MenuEntry[]>(() => [
    ...this.jobEntries(),
    ...this.pageEntries(),
    {
      text: 'Keyboard shortcuts',
      icon: 'info',
      key: '?',
      // The focus returns to the button that opened this menu.
      run: () => this.shortcuts.openList(this.surface.origin ?? undefined),
    },
    ...this.signOutEntries(),
  ]);

  private jobEntries(): MenuEntry[] {
    const job = jobLine(this.jobs.running());

    return job
      ? [{ text: job.title, hint: job.hint, icon: 'clock', link: job.path }, 'separator']
      : [];
  }

  private pageEntries(): MenuEntry[] {
    const archived = this.archived();

    return MENU_ENTRIES.map(({ label, icon, path, showsArchivedCount }) => ({
      text: label,
      icon,
      link: path,
      aside: showsArchivedCount && archived !== null ? String(archived) : undefined,
    }));
  }

  /** With sign-in turned off there is nothing to sign out of. */
  private signOutEntries(): MenuEntry[] {
    return this.signingOut.isOffered()
      ? ['separator', { text: 'Sign out', icon: 'right', run: () => void this.signingOut.run() }]
      : [];
  }
}
