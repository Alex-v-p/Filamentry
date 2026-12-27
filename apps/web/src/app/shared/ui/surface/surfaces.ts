import { Location } from '@angular/common';
import { FocusTrapFactory } from '@angular/cdk/a11y';
import { Overlay } from '@angular/cdk/overlay';
import { ViewportRuler } from '@angular/cdk/scrolling';
import {
  DOCUMENT,
  EnvironmentInjector,
  Injectable,
  Type,
  afterNextRender,
  effect,
  inject,
  untracked,
} from '@angular/core';
import { NavigationEnd, Router } from '@angular/router';

import { SessionCache } from '../../../core/data/session-cache';
import { firstFocus } from './first-focus';
import { rememberPlace } from './focus-return';
import { OpenSurface } from './open-surface';
import { PageLock } from './page-lock';
import { PhoneForm } from './phone-form';
import { listenToClosing } from './surface-closing';
import { drawContent } from './surface-content';
import { SurfaceEntry, canLieOn, markOrigin } from './surface-entry';
import { SurfaceHistory, pathOf } from './surface-history';
import { fitBesideControl, fitFullPage, placeSurface } from './surface-layout';
import { SurfaceOpener, SurfaceOptions, SurfaceRef } from './surface-types';
import { Tooltips } from './tooltips';

/**
 * Opens menus, popovers, pick lists, drawers and dialogs (docs/design/flows/D0.md): one at a time,
 * except a pick list that belongs to a field inside another surface. One that is saving or has
 * unsaved changes doesn't make room: then the new one doesn't open, or waits (`waitsForRoom`).
 */
@Injectable({ providedIn: 'root' })
export class Surfaces implements SurfaceOpener {
  private readonly document = inject(DOCUMENT);

  private readonly environmentInjector = inject(EnvironmentInjector);

  private readonly focusTraps = inject(FocusTrapFactory);

  private readonly history = inject(SurfaceHistory);

  private readonly location = inject(Location);

  private readonly overlay = inject(Overlay);

  private readonly phoneForm = inject(PhoneForm);

  private readonly router = inject(Router);

  private readonly tooltips = inject(Tooltips);

  /** From back to front. */
  private entries: SurfaceEntry[] = [];

  /** Questions that open once the surface in their way has closed, see `waitsForRoom`. */
  private readonly waiting = new Set<SurfaceRef<unknown>>();

  /** Closed surfaces that still take their last steps, see `beforeClosed`. */
  private readonly leaving = new Set<OpenSurface>();

  private readonly pageLock = new PageLock(this.document);

  constructor() {
    this.history.whenBack(() => this.top?.surface.requestClose('back'));

    this.router.events.subscribe((event) => {
      if (event instanceof NavigationEnd) {
        this.closeOnOtherPages(pathOf(event.urlAfterRedirects));
      }
    });

    // They are about the owner's data, and what was in their way closes with the sign-out.
    inject(SessionCache).register(() => this.waiting.forEach((surface) => surface.close()));

    inject(ViewportRuler)
      .change()
      .subscribe(() => this.entries.forEach((entry) => this.fit(entry)));

    let wasPhone = this.phoneForm.isPhone();

    effect(() => {
      const isPhone = this.phoneForm.isPhone();

      // The first run comes after the first surface has opened, and has nothing to change.
      if (isPhone !== wasPhone) {
        wasPhone = isPhone;
        untracked(() => this.changeForm());
      }
    });
  }

  private get top(): SurfaceEntry | undefined {
    return this.entries.at(-1);
  }

  open<Component, Data = undefined, Result = void>(
    component: Type<Component>,
    options: SurfaceOptions<Data>,
  ): SurfaceRef<Result> {
    this.tooltips.hide();

    const surface = new OpenSurface<Data, Result>(options, this.phoneForm.isPhone, (closing) =>
      this.remove(closing as unknown as OpenSurface),
    );

    this.show(surface, component, options, options.origin ?? this.focusedElement());

    return surface;
  }

  /**
   * Puts the surface on the screen: at once, or after the question of the one in its way and once
   * the address of a closed one is left.
   */
  private show<Component, Data, Result>(
    surface: OpenSurface<Data, Result>,
    component: Type<Component>,
    options: SurfaceOptions<Data>,
    openedFrom: HTMLElement | null,
  ): void {
    this.waiting.delete(surface);

    // Closed by its caller while it waited.
    if (!surface.isOpen()) {
      return;
    }

    const room = this.makeRoomFor(options, openedFrom);
    const { origin, blocker } = room;

    if (blocker) {
      const showOnceClosed = () =>
        void blocker.closed.then(() => this.show(surface, component, options, origin));

      if (options.waitsForRoom) {
        this.waiting.add(surface);
        showOnceClosed();

        return;
      }

      // "Discard changes" goes on to what was asked for, "Keep editing" drops it.
      const isWaiting = blocker.whenAnswered((discarded) => {
        if (discarded) {
          showOnceClosed();
        } else {
          surface.close();
        }
      });

      // Saving: there is no question to wait for.
      if (!isWaiting) {
        surface.close();
      }

      return;
    }

    if (this.isAddressChanging()) {
      this.pageLock.update(this.entries);
      void this.addressLeft().then(() => this.show(surface, component, options, origin));

      return;
    }

    const overlayRef = drawContent(component, surface, {
      overlay: this.overlay,
      parent: this.environmentInjector,
    });

    // It can close itself while it is first drawn, before there is anything to take away. Left
    // on the screen it would count as closed, and nothing could close it any more.
    if (!surface.isOpen()) {
      overlayRef.dispose();

      if (origin && !this.focusedElement()) {
        rememberPlace(origin).restore();
      }

      return;
    }

    const entry: SurfaceEntry = {
      surface: surface as unknown as OpenSurface,
      options,
      overlayRef,
      focusTrap: this.focusTraps.create(overlayRef.overlayElement),
      origin,
      place: origin ? rememberPlace(origin) : null,
      path: this.router.currentNavigation() ? null : pathOf(this.location.path()),
    };

    overlayRef.overlayElement.tabIndex = -1;
    overlayRef.overlayElement.style.outline = 'none';

    this.entries.push(entry);
    markOrigin(entry, true);
    listenToClosing(entry, () => this.top === entry);
    this.arrange(entry);
    this.pageLock.update(this.entries);
    this.followHistory();
    this.focusFirst(entry);
  }

  /**
   * Sizes the full pages again. For the phone tabs, which go away for the on-screen keyboard and
   * come back without the window changing size.
   */
  fitPages(): void {
    if (!this.entries.length) {
      return;
    }

    // Once the tabs are really there, or gone.
    afterNextRender(
      () =>
        this.entries
          .filter(({ surface }) => surface.form() === 'page')
          .forEach(({ overlayRef }) => fitFullPage(overlayRef, this.document)),
      { injector: this.environmentInjector },
    );
  }

  /** Whether it is on the screen, opened by this service. */
  holds(surface: OpenSurface): boolean {
    return this.entries.some((entry) => entry.surface === surface);
  }

  /**
   * Closes what lies on this surface, so that it can ask something. False when one of them has to
   * stay, or when it is no longer open.
   */
  uncover(surface: OpenSurface): boolean {
    while (this.top && this.top.surface !== surface) {
      const above = this.top;

      if (!above.surface.mayClose('replaced')) {
        return false;
      }

      this.takeAway(above);
      above.surface.close();
    }

    this.pageLock.update(this.entries);

    return !!this.top;
  }

  /**
   * Closes what the new surface can't lie on. Returns the control the focus goes back to, and the
   * surface that has to stay, if one does.
   */
  private makeRoomFor(
    options: SurfaceOptions<unknown>,
    openedFrom: HTMLElement | null,
  ): { origin: HTMLElement | null; blocker: OpenSurface | null } {
    let origin = openedFrom;
    let closed: SurfaceEntry | null = null;

    while (this.top && !canLieOn(this.top, options, origin)) {
      const below = this.top;
      const isInside = !!origin && below.overlayRef.overlayElement.contains(origin);
      const isNextQuestion = !!options.waitsForRoom && !!below.options.waitsForRoom;

      if (isNextQuestion || !below.surface.mayClose('replaced')) {
        this.pageLock.update(this.entries);

        if (!this.focusedElement()) {
          closed?.place?.restore();
        }

        // By the time it can open, the control may have gone with the surface.
        return { origin: isInside ? below.origin : origin, blocker: below.surface };
      }

      if (isInside) {
        // The control disappears with its surface.
        origin = below.origin;
      }

      this.takeAway(below);
      below.surface.close();
      closed = below;
    }

    return { origin, blocker: null };
  }

  /**
   * Whether a closed surface is about to leave its address. Opened now, the next one would count as
   * part of the page that is left: it would close, or ask whether its changes may be lost. The
   * question of a page that is being left does open, because the navigation waits for its answer.
   */
  private isAddressChanging(): boolean {
    return this.leaving.size > 0 && !this.router.currentNavigation();
  }

  private async addressLeft(): Promise<void> {
    await Promise.all([...this.leaving].map((surface) => surface.closed));
  }

  private async remove(surface: OpenSurface): Promise<void> {
    if (surface.hasLastSteps) {
      this.leaving.add(surface);
      void surface.closed.then(() => this.leaving.delete(surface));
    }

    const index = this.entries.findIndex((entry) => entry.surface === surface);

    if (index >= 0) {
      // A pick list can't stay without the surface it belongs to; a dialog in between can.
      const above = this.entries.slice(index + 1);
      const independent = above.findIndex(({ options }) => options.keepsBelow);
      const belonging = independent < 0 ? above : above.slice(0, independent);

      belonging.forEach((entry) => {
        this.takeAway(entry);
        entry.surface.close();
      });

      const entry = this.entries[index];
      const hadFocus = this.hasFocusOrNobodyHas(entry);

      this.takeAway(entry);
      this.pageLock.update(this.entries);

      if (hadFocus) {
        entry.place?.restore();
      }
    }

    await this.history.settled();
  }

  /** Off the screen, without moving the focus. */
  private takeAway(entry: SurfaceEntry): void {
    this.entries = this.entries.filter((other) => other !== entry);
    markOrigin(entry, false);

    entry.focusTrap.destroy();
    entry.overlayRef.dispose();

    this.followHistory();
  }

  private closeOnOtherPages(path: string): void {
    for (const entry of [...this.entries].reverse()) {
      entry.path ??= path;

      if (entry.path !== path) {
        this.takeAway(entry);
        entry.surface.close();
      }
    }

    this.pageLock.update(this.entries);
  }

  /** The window went past 900 px: the same content, in its other form. */
  private changeForm(): void {
    if (!this.entries.length) {
      return;
    }

    const focused = this.focusedElement();

    this.entries.forEach((entry) => this.arrange(entry));
    this.pageLock.update(this.entries);
    this.followHistory();

    afterNextRender(
      () => {
        this.entries.forEach((entry) => entry.overlayRef.updatePosition());

        // Buttons change their order between the forms, and moving them loses the focus.
        if (focused?.isConnected && this.document.activeElement !== focused) {
          focused.focus();
        }
      },
      { injector: this.environmentInjector },
    );
  }

  private arrange(entry: SurfaceEntry): void {
    const { surface, overlayRef, options, origin, focusTrap } = entry;
    const form = surface.form();

    placeSurface(
      this.overlay,
      overlayRef,
      { kind: surface.kind, form, origin, width: options.width },
      this.document,
    );

    focusTrap.enabled = surface.isModal() || form === 'popover';
  }

  /** After a change of the window; the phone tabs go away for the on-screen keyboard. */
  private fit({ surface, overlayRef, origin }: SurfaceEntry): void {
    if (surface.form() === 'page') {
      fitFullPage(overlayRef, this.document);
    } else if (!surface.isModal()) {
      fitBesideControl(overlayRef, origin, this.document);
      overlayRef.updatePosition();
    }
  }

  /** On a wide window only a drawer has a place in the history. */
  private followHistory(): void {
    const isPhone = this.phoneForm.isPhone();

    this.history.follow(
      this.entries
        .filter(({ surface }) => isPhone || surface.kind === 'drawer')
        .map(({ surface, options }) => ({
          address: surface.kind === 'drawer' ? (options.address ?? null) : null,
        })),
    );
  }

  private focusFirst(entry: SurfaceEntry): void {
    afterNextRender(
      () => {
        if (this.top !== entry) {
          return;
        }

        const pane = entry.overlayRef.overlayElement;

        entry.overlayRef.updatePosition();
        (firstFocus(pane, entry.surface.kind, entry.surface.form()) ?? pane).focus();
      },
      { injector: this.environmentInjector },
    );
  }

  private hasFocusOrNobodyHas(entry: SurfaceEntry): boolean {
    const focused = this.focusedElement();

    return !focused || entry.overlayRef.overlayElement.contains(focused);
  }

  private focusedElement(): HTMLElement | null {
    const focused = this.document.activeElement;

    return focused instanceof HTMLElement && focused !== this.document.body ? focused : null;
  }
}
