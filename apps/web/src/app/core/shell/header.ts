import { Component, ElementRef, input, output, viewChild } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../../shared/ui/icon/icon';
import { Tooltip } from '../../shared/ui/surface/tooltip';
import { AlertsBell } from './alerts-bell';
import { BrandMark } from './brand-mark';
import type { Destination } from './page-info';
import type { PrinterStatus } from './printer-status';
import { ShellSearchField } from './shell-search-field';

const NAVIGATION: readonly { destination: Destination; label: string; path: string }[] = [
  { destination: 'library', label: 'Library', path: '/' },
  { destination: 'filament', label: 'Filament', path: '/filament' },
  { destination: 'planner', label: 'Planner', path: '/planner' },
  { destination: 'printer', label: 'Printer', path: '/printer' },
];

/** The desktop header, from 900 px. It scrolls away with the page. */
@Component({
  selector: 'app-header',
  imports: [AlertsBell, BrandMark, Icon, RouterLink, ShellSearchField, Tooltip],
  templateUrl: './header.html',
  host: { class: 'block' },
})
export class Header {
  /** 900 to 1099 px. */
  readonly compact = input(false);

  readonly current = input<Destination>();

  readonly status = input.required<PrinterStatus>();

  readonly alerts = input.required<number | null>();

  /** Failures that gave no number because failures are muted. */
  readonly mutedFailures = input(0);

  /** A search in the field makes it wider. */
  readonly searching = input(false);

  readonly menuOpen = input(false);

  readonly menuRequested = output<HTMLElement>();

  protected readonly navigation = NAVIGATION;

  private readonly menuButton = viewChild.required<ElementRef<HTMLElement>>('menuButton');

  protected openMenu(): void {
    this.menuRequested.emit(this.menuButton().nativeElement);
  }

  /** Tapping the destination you're on goes to the top of its main page. */
  protected toTop(destination: Destination): void {
    if (this.current() === destination) {
      window.scrollTo(0, 0);
    }
  }
}
