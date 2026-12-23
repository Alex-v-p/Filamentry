import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../../shared/ui/icon/icon';
import { jobLine } from './job-line';
import { KeyboardShortcuts } from './keyboard-shortcuts';
import { MENU_ENTRIES } from './menu-entries';
import { ARCHIVED_COUNT, BACKGROUND_JOBS } from './shell-sources';
import { SignOut } from './sign-out';
import { SurfaceHost } from './surface-host';

/** The content of the header menu (boards P15.5 and P9.10). */
@Component({
  selector: 'app-header-menu',
  imports: [Icon, RouterLink],
  templateUrl: './header-menu.html',
  host: { class: 'block' },
})
export class HeaderMenu {
  private readonly jobs = inject(BACKGROUND_JOBS);

  private readonly shortcuts = inject(KeyboardShortcuts);

  protected readonly signingOut = inject(SignOut);

  protected readonly surfaces = inject(SurfaceHost);

  protected readonly archived = inject(ARCHIVED_COUNT).count;

  protected readonly entries = MENU_ENTRIES;

  protected readonly job = computed(() => jobLine(this.jobs.running()));

  protected openShortcuts(): void {
    // The focus returns to the menu button, which opened this menu.
    this.shortcuts.openList(this.surfaces.origin() ?? undefined);
  }

  protected signOut(): void {
    this.surfaces.close();
    void this.signingOut.run();
  }

  /** Arrows, Home and End move between the items. */
  protected move(event: KeyboardEvent): void {
    const menu = event.currentTarget as HTMLElement;
    const items = Array.from(menu.querySelectorAll<HTMLElement>('[role="menuitem"]'));
    const at = items.indexOf(event.target as HTMLElement);
    const targets: Record<string, number> = {
      ArrowDown: (at + 1) % items.length,
      ArrowUp: (at <= 0 ? items.length : at) - 1,
      Home: 0,
      End: items.length - 1,
    };

    const next = targets[event.key];

    if (next !== undefined) {
      event.preventDefault();
      items[next].focus();
    }
  }
}
