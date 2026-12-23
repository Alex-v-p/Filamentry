import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { DOCUMENT } from '@angular/common';
import { Router, RouterOutlet } from '@angular/router';

import type { SurfaceRef } from '../../shared/ui/surface';
import { SessionStore } from '../auth/session-store';
import { Clock } from '../format/clock';
import { BottomTabs } from './bottom-tabs';
import { Connection } from './connection';
import { currentPrinterStatus } from './current-printer-status';
import { DemoStrip } from './demo-strip';
import { Header } from './header';
import { HeaderMenu } from './header-menu';
import { KeyboardShortcuts, isTypingTarget } from './keyboard-shortcuts';
import { NavigationMemory } from './navigation-memory';
import { PageChrome } from './page-chrome';
import { focusPageTitle } from './page-title-focus';
import { PhoneTopBar } from './phone-top-bar';
import { ALERT_COUNT, SURFACE_OPENER } from './shell-sources';
import { ShellBanner } from './shell-banner';
import { ShellSearch } from './shell-search';
import { Viewport } from './viewport';

/** Everything around the signed-in pages: docs/design/D0.md, "Shell". */
@Component({
  selector: 'app-shell',
  imports: [BottomTabs, DemoStrip, Header, PhoneTopBar, RouterOutlet, ShellBanner],
  templateUrl: './shell.html',
  host: {
    class: 'block',
    '(focusin)': 'followFocus($event.target)',
    '(focusout)': 'followFocus($event.relatedTarget)',
  },
})
export class Shell {
  private readonly document = inject(DOCUMENT);

  private readonly session = inject(SessionStore);

  private readonly router = inject(Router);

  private readonly surfaces = inject(SURFACE_OPENER);

  private readonly menu = signal<SurfaceRef<void> | null>(null);

  protected readonly viewport = inject(Viewport);

  protected readonly connection = inject(Connection);

  protected readonly search = inject(ShellSearch);

  protected readonly page = inject(PageChrome).page;

  protected readonly now = inject(Clock).now;

  protected readonly alerts = inject(ALERT_COUNT).count;

  protected readonly status = currentPrinterStatus();

  private readonly typing = signal(false);

  /** The tabs make room for the on-screen keyboard. */
  protected readonly showsTabs = computed(() => !(this.viewport.isTouch() && this.typing()));

  protected readonly notPrivate = computed(() => !!this.session.session()?.insecure_cookie);

  protected readonly menuOpen = computed(() => this.menu()?.isOpen() ?? false);

  constructor() {
    const stopWatching = this.connection.watch();
    const stopListening = inject(KeyboardShortcuts).listen();

    inject(NavigationMemory).start();
    inject(DestroyRef).onDestroy(() => {
      stopWatching();
      stopListening();
    });
  }

  protected openMenu(origin: HTMLElement): void {
    this.menu.set(this.surfaces.open(HeaderMenu, { kind: 'menu', title: 'More', origin }));
  }

  protected skipToContent(event: Event): void {
    event.preventDefault();
    focusPageTitle(this.document);
  }

  protected followFocus(target: EventTarget | null): void {
    this.typing.set(isTypingTarget(target));
  }

  protected openPrivacyHelp(): void {
    // No page explains this yet; the settings are the nearest place.
    void this.router.navigateByUrl('/settings');
  }
}
