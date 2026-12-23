import { Location } from '@angular/common';
import { Injectable, inject } from '@angular/core';
import {
  NavigationCancel,
  NavigationEnd,
  NavigationError,
  NavigationSkipped,
  NavigationStart,
  Router,
} from '@angular/router';

/** Which entry of the browser history belongs to an open surface; 1 is the lowest. */
const DEPTH_KEY = 'surfaceDepth';

/** A browser that never reports the step back must not keep a surface from settling. */
const STEP_BACK_LIMIT_MS = 1_000;

export interface HistoryEntry {
  /** The query parameters of a drawer; null for a surface without an address. */
  address: Readonly<Record<string, string>> | null;
}

/**
 * Gives open surfaces an entry in the browser history, so that Back closes the surface instead of
 * leaving the page. The entries follow the surfaces: `follow` says which ones are wanted, and the
 * browser history is brought in line a moment later. That moment lets one surface take over the
 * entry of another, and a link inside a surface replace the entry instead of racing with it.
 */
@Injectable({ providedIn: 'root' })
export class SurfaceHistory {
  private readonly location = inject(Location);

  private readonly router = inject(Router);

  private wanted: readonly HistoryEntry[] = [];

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

  private onBack: () => void = () => undefined;

  constructor() {
    this.location.subscribe(() => this.browserMoved());

    this.router.events.subscribe((event) => {
      if (event instanceof NavigationStart) {
        this.letNavigationReplaceEntry(event);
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
    this.onBack = callback;
  }

  follow(entries: readonly HistoryEntry[]): void {
    this.wanted = entries;
    this.alignSoon();
  }

  /** Resolves when the history matches the open surfaces, so that navigating is safe. */
  settled(): Promise<void> {
    if (this.isAligned() && this.alignTimer === undefined) {
      return Promise.resolve();
    }

    return new Promise((resolve) => this.waiting.push(resolve));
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
      this.onBack();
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
      const lower = this.wanted.slice(0, this.wanted.indexOf(entry));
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
