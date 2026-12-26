import { Component, DestroyRef, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../../shared/ui/icon/icon';
import type { IconName } from '../../shared/ui/icon/icons';
import { Surfaces } from '../../shared/ui/surface/surfaces';
import type { Destination } from './page-info';

const TABS: readonly {
  destination: Destination;
  label: string;
  path: string;
  icon: IconName;
}[] = [
  { destination: 'library', label: 'Library', path: '/', icon: 'lib' },
  { destination: 'filament', label: 'Filament', path: '/filament', icon: 'spool' },
  { destination: 'planner', label: 'Planner', path: '/planner', icon: 'plan' },
  { destination: 'printer', label: 'Printer', path: '/printer', icon: 'printer' },
  { destination: 'more', label: 'More', path: '/more', icon: 'menu' },
];

/** The phone's tabs, fixed to the bottom above the safe area. */
@Component({
  selector: 'app-bottom-tabs',
  imports: [Icon, RouterLink],
  template: `
    <nav class="tabs z-10 !pb-[max(14px,env(safe-area-inset-bottom))]" aria-label="Main">
      @for (tab of tabs; track tab.path) {
        <a
          [routerLink]="tab.path"
          [attr.aria-current]="current() === tab.destination ? 'page' : null"
          (click)="toTop(tab.destination)"
        >
          <app-icon [name]="tab.icon" [size]="22" />

          {{ tab.label }}
        </a>
      }
    </nav>
  `,
})
export class BottomTabs {
  readonly current = input<Destination>();

  protected readonly tabs = TABS;

  constructor() {
    const surfaces = inject(Surfaces);

    // A full page ends above the tabs, so it follows them when they come and go.
    surfaces.fitPages();
    inject(DestroyRef).onDestroy(() => surfaces.fitPages());
  }

  /** Tapping the tab you're on goes to its main page, or to the top when already there. */
  protected toTop(destination: Destination): void {
    if (this.current() === destination) {
      window.scrollTo(0, 0);
    }
  }
}
