/**
 * Holds the list or a spool's page, and opens the drawer that the address names over it. The pages
 * aren't routes of their own, so that the one a drawer was opened from stays under it.
 */
import { Location } from '@angular/common';
import { Component, DestroyRef, effect, inject, signal, untracked } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, NavigationEnd, Router } from '@angular/router';
import { filter } from 'rxjs';

import { PageChrome } from '../../../core/shell/page-chrome';
import { SurfaceRef, Surfaces } from '../../../shared/ui/surface';
import { openAddSpoolDrawer } from '../add/add-spool-drawer';
import { filamentLinks } from '../data/filament-links';
import { openEditSpoolDrawer } from '../forms/edit-spool-drawer';
import { openSlotDrawer } from '../slots/slot-drawer';
import { SpoolPage } from '../spool/spool-page';
import { openWeighDrawer } from '../weigh/weigh-drawer';
import { DrawerAddress, PageAddress, filamentAddress, pageUnder } from './filament-address';
import { FilamentPage } from './filament-page';

interface OpenDrawer {
  /** Tells whether the address still names this drawer. */
  key: string;

  ref: SurfaceRef<unknown>;
}

@Component({
  selector: 'app-filament-frame',
  imports: [FilamentPage, SpoolPage],
  template: `
    @if (page(); as page) {
      @if (page.spoolId; as spoolId) {
        <app-spool-page [id]="spoolId" />
      } @else {
        <app-filament-page [query]="page.query" />
      }
    }
  `,
  host: { class: 'block' },
})
export class FilamentFrame {
  private readonly route = inject(ActivatedRoute);

  private readonly router = inject(Router);

  private readonly location = inject(Location);

  private readonly surfaces = inject(Surfaces);

  protected readonly page = signal<PageAddress | null>(null);

  private readonly drawer = signal<DrawerAddress | null>(null);

  private open: OpenDrawer | null = null;

  /** False when the drawer's address was the first one: there is no step to go back to. */
  private wasOpenedInApp = false;

  constructor() {
    inject(PageChrome).describe(() =>
      this.page()?.spoolId ? { kind: 'inside', up: filamentLinks.filament } : {},
    );

    this.router.events
      .pipe(
        filter((event) => event instanceof NavigationEnd),
        takeUntilDestroyed(),
      )
      .subscribe(() => this.follow());

    this.follow();

    effect(() => {
      const drawer = this.drawer();

      untracked(() => this.show(drawer));
    });

    inject(DestroyRef).onDestroy(() => this.closeDrawer());
  }

  private follow(): void {
    const child = this.route.snapshot.firstChild;

    if (!child) {
      return;
    }

    const address = filamentAddress(child);
    const navigation = this.router.currentNavigation() ?? this.router.lastSuccessfulNavigation();

    this.wasOpenedInApp = !!navigation?.previousNavigation;

    if ('page' in address) {
      this.page.set(address.page);
      this.drawer.set(null);
    } else {
      this.page.set(pageUnder(address.drawer, this.page()));
      this.drawer.set(address.drawer);
    }
  }

  private show(drawer: DrawerAddress | null): void {
    const key = drawer ? JSON.stringify(drawer) : null;

    if (key === (this.open?.key ?? null)) {
      return;
    }

    this.closeDrawer();

    if (!drawer) {
      return;
    }

    const opened = { key: key!, ref: this.openDrawer(drawer) };

    this.open = opened;
    void opened.ref.closed.then(() => this.drawerClosed(opened));
  }

  private openDrawer(drawer: DrawerAddress): SurfaceRef<unknown> {
    switch (drawer.kind) {
      case 'weigh':
        return openWeighDrawer(this.surfaces, { spoolId: drawer.spoolId });
      case 'add':
        return openAddSpoolDrawer(this.surfaces, { name: '' });
      case 'slot':
        return openSlotDrawer(this.surfaces, { slot: drawer.slot });
      case 'edit':
        return openEditSpoolDrawer(this.surfaces, {
          spoolId: drawer.spoolId,
          field: drawer.field,
        });
    }
  }

  private closeDrawer(): void {
    const opened = this.open;

    this.open = null;
    opened?.ref.close();
  }

  /** Closed by its own buttons, X or Escape: the address still names it, so leave it. */
  private async drawerClosed(opened: OpenDrawer): Promise<void> {
    if (this.open !== opened) {
      return;
    }

    // The surface has just taken back its own step in the history. The router answers that in a
    // timer, which would cancel a navigation that is started before it.
    await new Promise((resolve) => setTimeout(() => setTimeout(resolve)));

    // Something else may have changed the address meanwhile.
    if (this.open !== opened) {
      return;
    }

    this.open = null;
    this.drawer.set(null);

    if (this.wasOpenedInApp) {
      this.location.back();
      return;
    }

    const page = this.page()!;
    const path = page.spoolId ? filamentLinks.spool(page.spoolId) : filamentLinks.filament;

    void this.router.navigate([path], { queryParams: page.query, replaceUrl: true });
  }
}
