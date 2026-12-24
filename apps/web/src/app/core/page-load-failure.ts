import { DOCUMENT } from '@angular/common';
import { Component, DestroyRef, Injectable, InjectionToken, inject, signal } from '@angular/core';
import { NavigationEnd, NavigationError, Router, Routes } from '@angular/router';
import { Observable, firstValueFrom, isObservable } from 'rxjs';

import { Button } from '../shared/ui/button/button';
import { UnsavedChanges } from '../shared/ui/surface/leave-page';
import { injectSurface } from '../shared/ui/surface/open-surface';
import { SurfaceFrame, SurfaceMain } from '../shared/ui/surface/surface-frame';
import { SurfaceHistory } from '../shared/ui/surface/surface-history';
import type { SurfaceRef } from '../shared/ui/surface/surface-types';
import { Surfaces } from '../shared/ui/surface/surfaces';
import { PageHold } from './auth/page-hold';

/*
 * A page that comes as a file of its own can fail to load: the server is away, or it was updated and
 * the file this tab asks for is gone. Everything here is in the app's first files, so it still works.
 */

/** Which updated app this tab was last loaded anew for, so that it does so only once. */
const RELOADED_FOR_KEY = 'filamentry.reloaded-for';

/** As long as a status request gets before it counts as missed: docs/design/D0.md, "Offline". */
const ANSWER_LIMIT_MS = 5_000;

/** The app's entry file. Its name changes whenever any file of the app does. */
const ENTRY_FILE = /(^|\/)main(-[\w-]+)?\.js$/;

/** The file of a lazy page didn't come, whatever the browser says about why. */
class PageFileFailed extends Error {
  constructor(cause: unknown) {
    super('A page file could not be loaded.', { cause });
  }
}

/**
 * Marks the failures of every lazy loader in these routes, also of the routes they load. Browsers
 * word a failed import each their own way, so the words are not what tells it apart.
 */
export function markLoadFailures(routes: Routes): Routes {
  return routes.map((route) => {
    const { children, loadComponent, loadChildren } = route;
    const marked = { ...route };

    if (children) {
      marked.children = markLoadFailures(children);
    }

    if (loadComponent) {
      marked.loadComponent = () => markFailure(loadComponent);
    }

    if (loadChildren) {
      marked.loadChildren = async () => {
        const loaded = await markFailure(loadChildren);

        return Array.isArray(loaded) ? markLoadFailures(loaded) : loaded;
      };
    }

    return marked;
  });
}

/** Calls the loader at once: the router expects that for the injection context. */
async function markFailure<Loaded>(
  load: () => Loaded | Observable<Loaded> | Promise<Loaded>,
): Promise<Loaded> {
  try {
    const loading = load();

    return await (isObservable(loading) ? firstValueFrom(loading) : loading);
  } catch (error) {
    throw new PageFileFailed(error);
  }
}

/**
 * Loads an address from the server again, not through the router. The address changes only when
 * the page really goes: the browser may still ask, and the owner may stay.
 */
export function loadFromServer(window: Window, address: string): void {
  const { location, history } = window;
  const target = new URL(address, location.href);

  if (target.pathname !== location.pathname || target.search !== location.search) {
    location.assign(target.href);
    return;
  }

  // Assigning an address that differs only after "#" would not load anything.
  if (target.href !== location.href) {
    history.replaceState(history.state, '', target.href);
  }

  location.reload();
}

/** A token, for the tests. */
export const LOAD_ADDRESS = new InjectionToken<(address: string) => void>('LOAD_ADDRESS', {
  providedIn: 'root',
  factory: () => {
    const window = inject(DOCUMENT).defaultView!;

    return (address) => loadFromServer(window, address);
  },
});

/** `updated`: the server now has another version of the app than the one in this tab. */
type ServerAnswer = { kind: 'away' | 'same' } | { kind: 'updated'; version: string };

type Failure = 'away' | 'not-loaded';

interface PageLoadData {
  failure: Failure;

  tryAgain: () => Promise<void>;

  canClose: boolean;
}

@Component({
  selector: 'app-page-load-failed',
  imports: [Button, SurfaceFrame, SurfaceMain],
  host: {
    class: 'block',
    // With no page behind it there is nothing to close it for.
    '[class]': "surface.data.canClose ? '' : '[&_[aria-label=Close]]:hidden'",
  },
  template: `
    <app-surface-frame>
      @if (surface.data.failure === 'away') {
        <p>
          Your library is safe. Check that the server is on, and that this device is on your home
          network or VPN.
        </p>
      } @else {
        <!-- ASSUMPTION(app-updated): the design has no words for a page whose file is gone. -->
        <p>Your library is safe.</p>
      }

      <button
        surfaceMain
        appButton
        type="button"
        kind="primary"
        data-surface-focus
        [busy]="isTrying()"
        busyText="Loading"
        (click)="tryAgain()"
      >
        Try again
      </button>
    </app-surface-frame>
  `,
})
class PageLoadFailed {
  protected readonly surface = injectSurface<PageLoadData>();

  protected readonly isTrying = signal(false);

  protected async tryAgain(): Promise<void> {
    this.isTrying.set(true);
    await this.surface.data.tryAgain();
    this.isTrying.set(false);
  }
}

@Injectable({ providedIn: 'root' })
export class PageLoadFailure {
  private readonly document = inject(DOCUMENT);

  private readonly router = inject(Router);

  private readonly hold = inject(PageHold);

  private readonly unsaved = inject(UnsavedChanges);

  private readonly surfaces = inject(Surfaces);

  private readonly history = inject(SurfaceHistory);

  private readonly loadAddress = inject(LOAD_ADDRESS);

  /** Where the owner wanted to go last. */
  private wanted = '/';

  /** How many pages had opened when that failed. */
  private arrivalsAtFailure = 0;

  private arrivals = 0;

  private message: SurfaceRef<void> | null = null;

  private isAsking = false;

  constructor() {
    const events = this.router.events.subscribe((event) => {
      if (event instanceof NavigationEnd) {
        this.arrivals++;
      }
    });

    inject(DestroyRef).onDestroy(() => events.unsubscribe());
  }

  async handle(address: string): Promise<void> {
    this.wanted = address;
    this.arrivalsAtFailure = this.arrivals;

    // Under "Sign in again" the page stays. An open message already offers to try the new address.
    if (this.isAsking || this.message || this.hold.isHeld()) {
      return;
    }

    this.isAsking = true;

    const server = await askServer(this.document);

    // Another page opened meanwhile, or the session ended: the owner is not waiting for this one.
    const isOutdated = this.arrivals !== this.arrivalsAtFailure || this.hold.isHeld();

    if (!isOutdated) {
      // Only once for one version: if that didn't help, loading again would go on for ever.
      if (server.kind === 'updated' && !wasReloadedFor(server.version)) {
        await this.leaveFor(this.wanted, server.version);
      } else {
        this.show(server.kind === 'away' ? 'away' : 'not-loaded');
      }
    }

    this.isAsking = false;
  }

  /**
   * Loads the address anew. With something typed that isn't saved it asks first, as for any page.
   * `version` is the updated app this is done for on its own.
   */
  private async leaveFor(address: string, version?: string): Promise<void> {
    if (!(await this.unsaved.confirmLeaving())) {
      return;
    }

    // Noted only now: after "Keep editing" nothing was tried. Without a note it could loop.
    if (version !== undefined && !rememberReload(version)) {
      this.show('not-loaded');
      return;
    }

    // A window that just closed still takes its step out of the history.
    await this.history.settled();
    this.loadAddress(address);
  }

  private show(failure: Failure): void {
    const canClose = this.router.navigated;

    const message = this.surfaces.open<PageLoadFailed, PageLoadData>(PageLoadFailed, {
      kind: 'dialog',
      title: failure === 'away' ? 'Can’t reach Filamentry' : 'This page didn’t load',
      data: { failure, tryAgain: () => this.tryAgain(failure), canClose },
      // Over an open drawer or dialog, so that what is typed there stays.
      keepsBelow: true,
      ignoreOutsideClick: true,
      canClose: () => canClose,
    });

    this.message = message;

    void message.closed.then(() => {
      if (this.message === message) {
        this.message = null;
      }
    });
  }

  /** Only loading the whole address fetches a file again that failed once. */
  private async tryAgain(shown: Failure): Promise<void> {
    const message = this.message;
    const server = await askServer(this.document);
    const stillAway = server.kind === 'away';

    // Closed meanwhile, such as by opening another page; or the title still fits.
    if (!message?.isOpen() || (stillAway && shown === 'away')) {
      return;
    }

    message.close();
    // Only one of these at a time, and the question about unsaved changes may follow.
    await message.closed;

    if (stillAway) {
      this.show('away');
    } else {
      await this.leaveFor(this.wanted);
    }
  }
}

/** For `withNavigationErrorHandler`. Other errors of a navigation are left as they are. */
export function handlePageLoadFailure({ error, url }: NavigationError): void {
  if (error instanceof PageFileFailed) {
    void inject(PageLoadFailure).handle(url);
  }
}

/** Reads the app's start page, which the server never lets the browser keep. */
async function askServer(document: Document): Promise<ServerAnswer> {
  try {
    const response = await fetch(document.baseURI, {
      cache: 'no-store',
      signal: AbortSignal.timeout(ANSWER_LIMIT_MS),
    });
    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    const version = entryFileOf(page);

    // A proxy's own error page has no app in it.
    if (!response.ok || version === null) {
      return { kind: 'away' };
    }

    const running = entryFileOf(document);
    const isUpdated = running !== null && running !== version;

    return isUpdated ? { kind: 'updated', version } : { kind: 'same' };
  } catch {
    return { kind: 'away' };
  }
}

function entryFileOf(page: Document): string | null {
  const sources = [...page.querySelectorAll('script[src]')].map(
    (script) => script.getAttribute('src') ?? '',
  );

  return sources.find((source) => ENTRY_FILE.test(source)) ?? null;
}

/** Also true when the browser can't remember, so that nothing is loaded on its own. */
function wasReloadedFor(version: string): boolean {
  try {
    return sessionStorage.getItem(RELOADED_FOR_KEY) === version;
  } catch {
    return true;
  }
}

/** False when the browser can't remember it. */
function rememberReload(version: string): boolean {
  try {
    sessionStorage.setItem(RELOADED_FOR_KEY, version);

    return true;
  } catch {
    return false;
  }
}
