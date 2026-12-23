import { Location } from '@angular/common';
import { Injectable, inject } from '@angular/core';
import {
  GuardsCheckEnd,
  NavigationCancel,
  NavigationEnd,
  NavigationError,
  NavigationSkipped,
  NavigationStart,
  Router,
} from '@angular/router';

/** Which entry of the browser history belongs to an open surface or a held step; 1 is the lowest. */
const DEPTH_KEY = 'surfaceDepth';

/**
 * Angular's number of the page in the history, which it uses to return after a refused Back
 * (`canceledNavigationResolution: 'computed'`). Our entries copy the number of their page.
 */
const PAGE_NUMBER_KEY = 'ɵrouterPageId';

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

  /** Entries that a navigation under way will replace. */
  private takenByNavigation = 0;

  private waiting: (() => void)[] = [];

  private closeTopSurface: () => void = () => undefined;

  constructor() {
    this.location.subscribe(() => this.browserMoved());

    this.router.events.subscribe((event) => {
      if (event instanceof NavigationStart) {
        this.letNavigationReplaceEntry(event);
      } else if (event instanceof GuardsCheckEnd && event.shouldActivate) {
        this.numberReplacedEntry();
      } else if (event instanceof NavigationEnd) {
        this.takenByNavigation = 0;
        this.alignSoon();
      } else if (
        event instanceof NavigationCancel ||
        event instanceof NavigationError ||
        event instanceof NavigationSkipped
      ) {
        this.present += this.takenByNavigation;
        this.takenByNavigation = 0;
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

  private get wanted(): readonly HistoryEntry[] {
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
    if (this.isSteppingBack || this.router.currentNavigation()) {
      // Nothing to change: a navigation may be waiting for this, as when leaving a page is asked.
      if (this.isAligned()) {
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
    this.isSteppingBack = true;
    this.stepBackTimer = setTimeout(
      () => this.steppedBack(this.present - steps),
      STEP_BACK_LIMIT_MS,
    );
    this.location.historyGo(-steps);
  }

  private steppedBack(present: number): void {
    clearTimeout(this.stepBackTimer);
    this.isSteppingBack = false;
    this.present = present;
    this.align();
  }

  private browserMoved(): void {
    if (this.isSteppingBack) {
      this.steppedBack(this.depthInBrowser());
      return;
    }

    const depth = this.depthInBrowser();

    if (this.present === 0 || depth >= this.present) {
      return;
    }

    const isSamePage = pathOf(this.location.path()) === pathOf(this.pageUrl);

    this.present = isSamePage ? depth : 0;

    if (isSamePage) {
      this.goBack();
      this.alignSoon();
    }
  }

  /** Going somewhere from inside a surface: the new page takes the place of the entry. */
  private letNavigationReplaceEntry(event: NavigationStart): void {
    const navigation = this.router.currentNavigation();

    if (event.navigationTrigger !== 'imperative' || this.present === 0 || !navigation) {
      return;
    }

    navigation.extras.replaceUrl = true;
    this.takenByNavigation = this.present;
    this.present = 0;
  }

  /**
   * The new page takes the place of our entry, which has the number of the page below it. With the
   * same number twice the router could not tell the two apart when Back is refused.
   */
  private numberReplacedEntry(): void {
    const state = this.location.getState() as Record<string, unknown> | null;
    const number = state?.[PAGE_NUMBER_KEY];

    if (this.takenByNavigation > 0 && typeof number === 'number') {
      this.location.replaceState(this.location.path(true), '', {
        ...state,
        [PAGE_NUMBER_KEY]: number + this.takenByNavigation,
      });
    }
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

export function pathOf(url: string): string {
  return url.split(/[?#]/)[0];
}
