import { Injectable, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NavigationEnd, NavigationStart, Router, UrlTree } from '@angular/router';

import type { PageInfo } from './page-info';

/** Signing in is no page to go back to. */
const NEVER_ORIGINS = ['/sign-in', '/setup'];

/**
 * Where each page was reached from, for the phone's back arrow on a page with more than one page
 * above it (docs/design/D0.md, "Back arrow on a phone"). Kept in memory: after a reload a page
 * counts as opened directly.
 */
@Injectable({ providedIn: 'root' })
export class BackTrail {
  private readonly router = inject(Router);

  private readonly origins = new Map<string, string>();

  private readonly url = signal(this.router.url);

  private isReturning = false;

  constructor() {
    this.router.events.pipe(takeUntilDestroyed()).subscribe((event) => {
      if (event instanceof NavigationStart) {
        this.isReturning = event.navigationTrigger === 'popstate';
      }

      if (event instanceof NavigationEnd) {
        this.follow(event.urlAfterRedirects);
      }
    });
  }

  /**
   * Where the arrow of the open page leads. A tree and no text, because `routerLink` would read the
   * question mark of a filtered address as part of the path.
   */
  target(page: PageInfo): UrlTree {
    return this.router.parseUrl(this.address(page));
  }

  private address(page: PageInfo): string {
    const direct = page.up ?? '/';
    const origin = this.origins.get(pathOf(this.url()));

    if (!origin || !page.alsoUp) {
      return direct;
    }

    const isAbove = page.alsoUp === 'any' || [direct, ...page.alsoUp].includes(pathOf(origin));

    return isAbove ? origin : direct;
  }

  private follow(url: string): void {
    const previous = this.url();
    const path = pathOf(url);
    const from = pathOf(previous);

    this.url.set(url);

    // Back and Forward return to a page that already knows where it came from. A page below is not
    // where one came from either, or the arrow of the two would lead to each other.
    const isArrival = !this.isReturning && from !== path && !from.startsWith(`${path}/`);

    if (isArrival && !NEVER_ORIGINS.includes(from)) {
      this.origins.set(path, previous);
    }
  }
}

function pathOf(url: string): string {
  return url.split(/[?#]/)[0];
}
