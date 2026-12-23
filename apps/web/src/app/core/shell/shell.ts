import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { DOCUMENT } from '@angular/common';
import { Router, RouterOutlet } from '@angular/router';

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
import { PageBanner } from './page-banner';
import { PageChrome } from './page-chrome';
import { focusPageTitle } from './page-title-focus';
import { PhoneTopBar } from './phone-top-bar';
import { transportOf } from './privacy';
import { ALERT_COUNT } from './shell-sources';
import { ShellSearch } from './shell-search';
import { SignOut } from './sign-out';
import { SurfaceHost } from './surface-host';
import { Viewport } from './viewport';

/** Everything around the signed-in pages: docs/design/D0.md, "Shell". */
@Component({
  selector: 'app-shell',
  imports: [BottomTabs, DemoStrip, Header, PageBanner, PhoneTopBar, RouterOutlet],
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

  private readonly surfaces = inject(SurfaceHost);

  protected readonly viewport = inject(Viewport);

  protected readonly connection = inject(Connection);

  protected readonly search = inject(ShellSearch);

  protected readonly signingOut = inject(SignOut);

  protected readonly page = inject(PageChrome).page;

  protected readonly now = inject(Clock).now;

  protected readonly alerts = inject(ALERT_COUNT).count;

  protected readonly status = currentPrinterStatus();

  private readonly typing = signal(false);

  /** The tabs make room for the on-screen keyboard. */
  protected readonly showsTabs = computed(() => !(this.viewport.isTouch() && this.typing()));

  protected readonly notPrivate = computed(
    () => !!transportOf(this.session.session()).insecure_cookie,
  );

  protected readonly menuOpen = computed(() => this.surfaces.content() === HeaderMenu);

  constructor() {
    const stopWatching = this.connection.watch();
    const stopListening = inject(KeyboardShortcuts).listen();

    inject(NavigationMemory).start();
    inject(DestroyRef).onDestroy(() => {
      stopWatching();
      stopListening();
      this.surfaces.close();
    });
  }

  protected openMenu(origin: HTMLElement): void {
    this.surfaces.open(HeaderMenu, { kind: 'menu', title: 'More', width: 260, origin });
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
