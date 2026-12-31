import { DOCUMENT, Location } from '@angular/common';
import { Injectable, inject } from '@angular/core';
import {
  ChildActivationEnd,
  Event,
  Navigation,
  NavigationCancel,
  NavigationCancellationCode,
  NavigationEnd,
  NavigationError,
  NavigationSkipped,
  NavigationStart,
  Router,
} from '@angular/router';

import { PageNumber } from './page-number';

/** Which entry of the browser history belongs to an open surface or a held step; 1 is the lowest. */
const DEPTH_KEY = 'surfaceDepth';

/** A browser that never reports the step back must not keep a surface from settling. */
const STEP_BACK_LIMIT_MS = 1_000;

export interface HistoryEntry {
  /** The query parameters of a drawer; null for a surface without an address. */
  address: Readonly<Record<string, string>> | null;
}

const NO_ADDRESS: HistoryEntry = { address: null };

/**
 * Gives open surfaces an entry in the browser history, so that Back closes the surface instead of
 * leaving the page. Something in the page itself can `hold` an entry too, such as selecting on a
 * phone; it lies under the surfaces.
 *
 * The entries follow the surfaces: `follow` says which ones are wanted, and the browser history is
 * brought in line a moment later. That moment lets one surface take over the entry of another, and
 * a link inside a surface replace the entry instead of racing with it.
 */
@Injectable({ providedIn: 'root' })
export class SurfaceHistory {
  private readonly location = inject(Location);

  private readonly router = inject(Router);

  private readonly window = inject(DOCUMENT).defaultView;

  private readonly pageNumber = new PageNumber(this.location);

  /** What Back ends in the page itself, the latest last. */
  private held: readonly (() => void)[] = [];

  private surfaces: readonly HistoryEntry[] = [];

  /** How many entries the browser has for surfaces now. */
  private present = 0;

  /** The address of the page itself, without a drawer. */
  private pageUrl = '';

  private isSteppingBack = false;

  private stepBackTimer: ReturnType<typeof setTimeout> | undefined;

  private alignTimer: ReturnType<typeof setTimeout> | undefined;

  /** True while a navigation is under way that will replace our entry. */
  private isTakenByNavigation = false;

  /** Starts again once a step back has left at most one entry for it to replace. */
  private waitingNavigation: Navigation | null = null;

  private waiting: (() => void)[] = [];

  /** How many changes need the entry of the page itself now, without surfaces on top. */
  private pageChanges = 0;

  private closeTopSurface: () => void = () => undefined;

  constructor() {
    this.location.subscribe(() => this.browserMoved());

    this.router.events.subscribe((event) => {
      if (event instanceof NavigationStart) {
        this.letNavigationReplaceEntry(event);
      } else if (event instanceof ChildActivationEnd && !event.snapshot.parent) {
        // All parts of the new page are on the screen, so loading it can't fail any more.
        if (this.isTakenByNavigation) {
          this.pageNumber.raise();
        }
      } else if (event instanceof NavigationEnd) {
        this.isTakenByNavigation = false;
        this.pageNumber.remember();
        this.alignSoon();
      } else if (event instanceof NavigationCancel || event instanceof NavigationError) {
        // The router takes no step back when another navigation takes over.
        const isTakenOver =
          event instanceof NavigationCancel &&
          (event.code === NavigationCancellationCode.Redirect ||
            event.code === NavigationCancellationCode.SupersededByNewNavigation);

        this.takeEntryBack();

        if (!isTakenOver && this.pageNumber.isReturning()) {
          this.expectStep(0);
        }

        this.alignSoon();
      } else if (event instanceof NavigationSkipped) {
        this.takeEntryBack();
        this.alignSoon();
      }
    });
  }

  /** Called when the person goes back while a surface is open. */
  whenBack(callback: () => void): void {
    this.closeTopSurface = callback;
  }

  follow(entries: readonly HistoryEntry[]): void {
    this.surfaces = entries;
    this.alignSoon();
  }

  /**
   * Lets Back call `onBack` once instead of leaving the page. The returned function gives the entry
   * up, for when it ended in another way.
   */
  hold(onBack: () => void): () => void {
    this.held = [...this.held, onBack];
    this.alignSoon();

    return () => this.release(onBack);
  }

  /** Resolves when the history matches the open surfaces, so that navigating is safe. */
  settled(): Promise<void> {
    if (this.isAligned() && this.alignTimer === undefined) {
      return Promise.resolve();
    }

    return new Promise((resolve) => this.waiting.push(resolve));
  }

  /**
   * For a change of the address that belongs to the page itself, such as a filter chosen in a
   * sheet. The entries of open surfaces make way until `change` has settled, so that it is a step
   * of its own; the surfaces themselves stay on the screen.
   */
  async onPageEntry<Result>(change: () => Promise<Result>): Promise<Result> {
    this.pageChanges += 1;

    try {
      if (this.present > 0) {
        this.alignSoon();
        await this.settled();
        await untilRouterAnswered();
      }

      return await change();
    } finally {
      this.pageChanges -= 1;
      this.alignSoon();
    }
  }

  /** Moves this many pages through the history. Settles once the page there is shown. */
  moveBy(steps: number): Promise<void> {
    return this.onPageEntry(
      () =>
        new Promise((resolve) => {
          const events = this.router.events.subscribe((event) => {
            if (isEndOfNavigation(event)) {
              finish();
            }
          });
          const timer = setTimeout(() => finish(), STEP_BACK_LIMIT_MS);
          const finish = () => {
            clearTimeout(timer);
            events.unsubscribe();
            resolve();
          };

          this.location.historyGo(steps);
        }),
    );
  }

  private get wanted(): readonly HistoryEntry[] {
    if (this.pageChanges > 0) {
      return [];
    }

    return [...this.held.map(() => NO_ADDRESS), ...this.surfaces];
  }

  private release(onBack: () => void): void {
    this.held = this.held.filter((other) => other !== onBack);
    this.alignSoon();
  }

  private goBack(): void {
    const onBack = this.held.at(-1);

    if (this.surfaces.length || !onBack) {
      this.closeTopSurface();
      return;
    }

    this.release(onBack);
    onBack();
  }

  private isAligned(): boolean {
    return !this.isSteppingBack && this.present === this.wanted.length;
  }

  private alignSoon(): void {
    clearTimeout(this.alignTimer);
    this.alignTimer = setTimeout(() => {
      this.alignTimer = undefined;
      this.align();
    });
  }

  private align(): void {
    // The end of the navigation or of the step back starts this again.
    if (this.isSteppingBack || this.waitingNavigation || this.router.currentNavigation()) {
      // Nothing to change now: the navigation may wait for this, as when leaving a page is asked.
      if (this.isAligned() || this.isTakenByNavigation) {
        this.releaseWaiting();
      }

      return;
    }

    if (this.present > this.wanted.length) {
      this.stepBack(this.present - this.wanted.length);
      return;
    }

    while (this.present < this.wanted.length) {
      this.addEntry(this.wanted[this.present]);
    }

    this.showAddress();
    this.releaseWaiting();
  }

  private releaseWaiting(): void {
    this.waiting.splice(0).forEach((resolve) => resolve());
  }

  private addEntry(entry: HistoryEntry): void {
    // The page is locked, which the browser notes as "at the top", and it would go there on the way
    // back. The lock itself puts the page back where it was.
    if (this.window) {
      this.window.history.scrollRestoration = 'manual';
    }

    if (this.present === 0) {
      const current = this.location.path(true);

      this.pageUrl = entry.address ? this.withoutAddress(current, entry.address) : current;

      if (current !== this.pageUrl) {
        // Opened from a link or after a reload: Back has to lead to the page itself.
        if (this.depthInBrowser() === 1) {
          this.present = 1;
          return;
        }
      }

      if (current !== this.pageUrl || this.depthInBrowser() > 0) {
        this.location.replaceState(this.pageUrl, '', this.stateWithDepth(0));
      }
    }

    this.present += 1;
    this.location.go(this.urlOf(entry), '', this.stateWithDepth(this.present));
  }

  /** One surface may have taken over the entry of another, with or without an address. */
  private showAddress(): void {
    const top = this.wanted.at(-1);

    if (top && this.location.path(true) !== this.urlOf(top)) {
      this.location.replaceState(this.urlOf(top), '', this.stateWithDepth(this.present));
    }
  }

  private stepBack(steps: number): void {
    this.expectStep(this.present - steps);
    this.location.historyGo(-steps);
  }

  /** Nothing may change in the history until the browser reports the step. */
  private expectStep(present: number): void {
    clearTimeout(this.stepBackTimer);
    this.isSteppingBack = true;
    this.stepBackTimer = setTimeout(() => this.steppedBack(present), STEP_BACK_LIMIT_MS);
  }

  private steppedBack(present: number): void {
    clearTimeout(this.stepBackTimer);
    this.isSteppingBack = false;
    this.present = present;

    if (this.waitingNavigation) {
      this.resumeNavigation();
    } else {
      this.align();
    }
  }

  private browserMoved(): void {
    if (this.isSteppingBack) {
      this.steppedBack(this.depthInBrowser());
      return;
    }

    const depth = this.depthInBrowser();
    const isSamePage = pathOf(this.location.path()) === pathOf(this.pageUrl);

    if (this.isTakenByNavigation && depth === 0) {
      this.isTakenByNavigation = false;

      // Back while the new page is loading, or while the question stands whether to leave.
      if (isSamePage) {
        this.goBack();
      }

      return;
    }

    if (this.present === 0 || depth >= this.present) {
      return;
    }

    this.present = isSamePage ? depth : 0;

    if (isSamePage) {
      this.goBack();
      this.alignSoon();
    }
  }

  /** Going somewhere from inside a surface: the new page takes the place of the entry. */
  private letNavigationReplaceEntry(event: NavigationStart): void {
    const navigation = this.router.currentNavigation();

    if (event.navigationTrigger !== 'imperative' || !navigation) {
      return;
    }

    if (this.present > 1 || this.isSteppingBack || this.waitingNavigation) {
      this.postpone(navigation);
    } else if (this.present === 1) {
      navigation.extras.replaceUrl = true;
      this.isTakenByNavigation = true;
      this.present = 0;
    }
  }

  private takeEntryBack(): void {
    if (this.isTakenByNavigation) {
      this.isTakenByNavigation = false;
      this.present = 1;
    }
  }

  /**
   * A navigation can replace one entry only, and the others would stay behind as dead steps. So it
   * stops, and starts again after a step back. For its caller the first attempt was cancelled.
   */
  private postpone(navigation: Navigation): void {
    this.waitingNavigation = navigation;

    // After every listener has heard of the start, and before the router goes on.
    queueMicrotask(() => {
      navigation.abort();

      if (!this.isSteppingBack && this.present > 1) {
        this.stepBack(this.present - 1);
      }
    });
  }

  private resumeNavigation(): void {
    void untilRouterAnswered().then(() => {
      const navigation = this.waitingNavigation;

      this.waitingNavigation = null;

      if (navigation) {
        void this.router.navigateByUrl(navigation.initialUrl, navigation.extras);
      }
    });
  }

  private depthInBrowser(): number {
    const state = this.location.getState() as Record<string, unknown> | null;
    const depth = state?.[DEPTH_KEY];

    return typeof depth === 'number' ? depth : 0;
  }

  private stateWithDepth(depth: number): Record<string, unknown> {
    return { ...(this.location.getState() as object | null), [DEPTH_KEY]: depth };
  }

  private urlOf(entry: HistoryEntry): string {
    if (!entry.address) {
      // A pick list on top of a drawer keeps the drawer's address.
      const lower = this.surfaces.slice(0, Math.max(0, this.surfaces.indexOf(entry)));
      const below = lower.filter((other) => other.address).at(-1);

      return below ? this.urlOf(below) : this.pageUrl;
    }

    const tree = this.router.parseUrl(this.pageUrl);

    tree.queryParams = { ...tree.queryParams, ...entry.address };

    return this.router.serializeUrl(tree);
  }

  private withoutAddress(url: string, address: Readonly<Record<string, string>>): string {
    const tree = this.router.parseUrl(url);
    const isPresent = Object.keys(address).some((name) => name in tree.queryParams);

    if (!isPresent) {
      return url;
    }

    tree.queryParams = Object.fromEntries(
      Object.entries(tree.queryParams).filter(([name]) => !(name in address)),
    );

    return this.router.serializeUrl(tree);
  }
}

/** The router answers a step back in a timer of its own, which would cancel an earlier start. */
export function untilRouterAnswered(): Promise<void> {
  return new Promise((resolve) => setTimeout(() => setTimeout(resolve)));
}

function isEndOfNavigation(event: Event): boolean {
  return (
    event instanceof NavigationEnd ||
    event instanceof NavigationCancel ||
    event instanceof NavigationError ||
    event instanceof NavigationSkipped
  );
}

export function pathOf(url: string): string {
  return url.split(/[?#]/)[0];
}
