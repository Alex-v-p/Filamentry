/**
 * Lets Back on a phone do what Escape does, without leaving the page: while something is held, it
 * has an entry of its own in the browser history.
 *
 * Stopgap: the surfaces service needs the same for its sheets and should own one shared helper.
 */
import { Location } from '@angular/common';
import { Injectable, inject } from '@angular/core';
import { NavigationEnd, NavigationStart, Router } from '@angular/router';

/** Marks the entry. Entries that surfaces add on top copy the state, so they carry it too. */
const STEP_KEY = 'selectionStep';

@Injectable({ providedIn: 'root' })
export class BackStep {
  private readonly location = inject(Location);

  private readonly router = inject(Router);

  private onBack: (() => void) | null = null;

  private isSteppingBack = false;

  private isBeingReplaced = false;

  constructor() {
    this.location.subscribe(() => this.browserMoved());

    this.router.events.subscribe((event) => {
      if (event instanceof NavigationStart) {
        this.letNavigationReplaceEntry(event);
      } else if (event instanceof NavigationEnd && this.isBeingReplaced) {
        // Still held after a change of page or sort: Back has to find the entry on top again.
        this.isBeingReplaced = false;
        this.addEntry();
      }
    });
  }

  /** Calls `onBack` when the person goes back. The returned function gives the entry up. */
  hold(onBack: () => void): () => void {
    this.onBack = onBack;
    this.addEntry();

    return () => this.release(onBack);
  }

  private release(onBack: () => void): void {
    if (this.onBack !== onBack) {
      return;
    }

    this.onBack = null;

    // After leaving the page the entry is no longer on top, and going back would undo that.
    if (this.isOnEntry()) {
      this.isSteppingBack = true;
      this.location.back();
    }
  }

  private browserMoved(): void {
    if (this.isSteppingBack) {
      this.isSteppingBack = false;

      // Something was held again before the browser got back.
      if (this.onBack) {
        this.addEntry();
      }

      return;
    }

    const onBack = this.onBack;

    if (onBack && !this.isOnEntry()) {
      this.onBack = null;
      onBack();
    }
  }

  private letNavigationReplaceEntry(event: NavigationStart): void {
    const navigation = this.router.currentNavigation();

    if (event.navigationTrigger === 'imperative' && this.onBack && this.isOnEntry() && navigation) {
      navigation.extras.replaceUrl = true;
      this.isBeingReplaced = true;
    }
  }

  private addEntry(): void {
    if (this.isSteppingBack || this.isOnEntry()) {
      return;
    }

    const state = { ...(this.location.getState() as object | null), [STEP_KEY]: true };

    this.location.go(this.location.path(true), '', state);
  }

  private isOnEntry(): boolean {
    const state = this.location.getState() as Record<string, unknown> | null;

    return state?.[STEP_KEY] === true;
  }
}
