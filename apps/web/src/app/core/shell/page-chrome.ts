import { DestroyRef, Injectable, computed, effect, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Title } from '@angular/platform-browser';
import { ActivatedRouteSnapshot, NavigationEnd, Router } from '@angular/router';
import { filter } from 'rxjs';

import type { PageInfo, PageOverride } from './page-info';

/** The title, actions and marked destination of the open page. */
@Injectable({ providedIn: 'root' })
export class PageChrome {
  private readonly router = inject(Router);

  private readonly fromRoute = signal<PageInfo | null>(null);

  private readonly overrides = signal<readonly (() => PageOverride)[]>([]);

  readonly page = computed<(PageInfo & PageOverride) | null>(() => {
    const route = this.fromRoute();

    if (!route) {
      return null;
    }

    return this.overrides().reduce<PageInfo & PageOverride>(
      (page, override) => ({ ...page, ...override() }),
      route,
    );
  });

  constructor() {
    const title = inject(Title);
    const read = () => this.fromRoute.set(pageOf(this.router.routerState.snapshot.root));

    read();
    this.router.events
      .pipe(
        filter((event) => event instanceof NavigationEnd),
        takeUntilDestroyed(),
      )
      .subscribe(read);

    effect(() => {
      const page = this.page();

      if (page) {
        title.setTitle(`${page.title}, Filamentry`);
      }
    });
  }

  /** Call in an injection context; the override ends with the caller. */
  describe(override: () => PageOverride): void {
    this.overrides.update((all) => [...all, override]);

    inject(DestroyRef).onDestroy(() =>
      this.overrides.update((all) => all.filter((entry) => entry !== override)),
    );
  }
}

/** The deepest route that says something about its page. */
function pageOf(route: ActivatedRouteSnapshot): PageInfo | null {
  let page: PageInfo | null = null;

  for (let current: ActivatedRouteSnapshot | null = route; current; current = current.firstChild) {
    page = (current.data['page'] as PageInfo | undefined) ?? page;
  }

  return page;
}
