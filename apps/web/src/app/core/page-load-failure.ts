import { DOCUMENT } from '@angular/common';
import { Component, Injectable, InjectionToken, inject, signal } from '@angular/core';
import { NavigationError, Router } from '@angular/router';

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

/** What browsers say when the file of a lazy page can't be fetched or run. */
const FILE_FAILED = /dynamically imported module|importing a module script failed/i;

/** The app's entry file. Its name changes whenever any file of the app does. */
const ENTRY_FILE = /(^|\/)main(-[\w-]+)?\.js$/;

/** Loads an address from the server again, not through the router. A token, for the tests. */
export const LOAD_ADDRESS = new InjectionToken<(address: string) => void>('LOAD_ADDRESS', {
  providedIn: 'root',
  factory: () => {
    const window = inject(DOCUMENT).defaultView!;

    return (address) => {
      // Assigning an address that differs only after "#" would not load anything.
      if (new URL(address, window.location.href).href !== window.location.href) {
        window.history.pushState(null, '', address);
      }

      window.location.reload();
    };
  },
});

/** `updated`: the server now has another version of the app than the one in this tab. */
type ServerAnswer = { kind: 'away' | 'same' } | { kind: 'updated'; version: string };

type Failure = 'away' | 'not-loaded';

interface PageLoadData {
  failure: () => Failure;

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
      @if (surface.data.failure() === 'away') {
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

  private readonly failure = signal<Failure>('away');

  /** Where the owner wanted to go last. */
  private wanted = '/';

  private message: SurfaceRef<void> | null = null;

  private isAsking = false;

  async handle(address: string): Promise<void> {
    this.wanted = address;

    // Under "Sign in again" the page stays. An open message already offers to try the new address.
    if (this.isAsking || this.message || this.hold.isHeld()) {
      return;
    }

    this.isAsking = true;

    const server = await askServer(this.document);

    // Only once for one version: if that didn't help, loading again would go on for ever.
    if (server.kind === 'updated' && rememberReload(server.version)) {
      await this.leaveFor(this.wanted);
    } else {
      this.show(server.kind === 'away' ? 'away' : 'not-loaded');
    }

    this.isAsking = false;
  }

  /** Loads the address anew. With something typed that isn't saved it asks first, as for any page. */
  private async leaveFor(address: string): Promise<void> {
    if (await this.unsaved.confirmLeaving()) {
      // A window that just closed still takes its step out of the history.
      await this.history.settled();
      this.loadAddress(address);
    }
  }

  private show(failure: Failure): void {
    this.failure.set(failure);

    const canClose = this.router.navigated;

    this.message = this.surfaces.open<PageLoadFailed, PageLoadData>(PageLoadFailed, {
      kind: 'dialog',
      title: failure === 'away' ? 'Can’t reach Filamentry' : 'This page didn’t load',
      data: { failure: this.failure, tryAgain: () => this.tryAgain(), canClose },
      ignoreOutsideClick: true,
      canClose: () => canClose,
    });

    void this.message.closed.then(() => (this.message = null));
  }

  /** Only loading the whole address fetches a file again that failed once. */
  private async tryAgain(): Promise<void> {
    const server = await askServer(this.document);

    if (server.kind === 'away') {
      this.failure.set('away');
      return;
    }

    const message = this.message;

    message?.close();
    // Only one window at a time: the question about unsaved changes may follow.
    await message?.closed;
    await this.leaveFor(this.wanted);
  }
}

/** For `withNavigationErrorHandler`. Other errors of a navigation are left as they are. */
export function handlePageLoadFailure({ error, url }: NavigationError): void {
  if (FILE_FAILED.test(String((error as Error | null)?.message))) {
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

/** False when this version was already tried, or when the browser can't remember that it was. */
function rememberReload(version: string): boolean {
  try {
    if (sessionStorage.getItem(RELOADED_FOR_KEY) === version) {
      return false;
    }

    sessionStorage.setItem(RELOADED_FOR_KEY, version);

    return true;
  } catch {
    return false;
  }
}
