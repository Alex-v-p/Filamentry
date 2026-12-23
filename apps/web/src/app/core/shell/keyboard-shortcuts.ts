import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';

import { ShellSearch } from './shell-search';
import { ShortcutsDialog } from './shortcuts-dialog';
import { ShortcutsSetting } from './shortcuts-setting';
import { SurfaceHost } from './surface-host';

const SECOND_KEY_MS = 1000;

const GO_TO: Readonly<Record<string, string>> = {
  l: '/',
  f: '/filament',
  p: '/planner',
  r: '/printer',
};

const MODIFIER_KEYS = new Set(['Shift', 'Control', 'Alt', 'Meta', 'CapsLock']);

/** Input types that take no text, so a letter pressed on them is not typing. */
const NOT_TYPED_IN = new Set(['button', 'checkbox', 'radio', 'range', 'reset', 'submit', 'color']);

/** `/`, `?` and `g` then a letter: docs/design/D0.md, "Keyboard". */
@Injectable({ providedIn: 'root' })
export class KeyboardShortcuts {
  private readonly document = inject(DOCUMENT);

  private readonly router = inject(Router);

  private readonly search = inject(ShellSearch);

  private readonly setting = inject(ShortcutsSetting);

  private readonly surfaces = inject(SurfaceHost);

  private secondKeyTimer: ReturnType<typeof setTimeout> | undefined;

  private awaitingSecondKey = false;

  constructor() {
    inject(DestroyRef).onDestroy(() => clearTimeout(this.secondKeyTimer));
  }

  /** Listens to the whole page. Call the result to stop. */
  listen(): () => void {
    const onKey = (event: KeyboardEvent) => this.handle(event);

    this.document.addEventListener('keydown', onKey);

    return () => this.document.removeEventListener('keydown', onKey);
  }

  /** Also the menu item, which works with single-key shortcuts off. */
  openList(origin?: HTMLElement): void {
    this.surfaces.open(ShortcutsDialog, {
      kind: 'dialog',
      title: 'Keyboard shortcuts',
      width: 680,
      origin: origin ?? (this.document.activeElement as HTMLElement | null) ?? undefined,
    });
  }

  private handle(event: KeyboardEvent): void {
    if (MODIFIER_KEYS.has(event.key)) {
      return;
    }

    const isSecondKey = this.awaitingSecondKey;

    this.awaitingSecondKey = false;
    clearTimeout(this.secondKeyTimer);

    if (!this.applies(event)) {
      return;
    }

    if (isSecondKey) {
      const path = GO_TO[event.key];

      if (path) {
        event.preventDefault();
        void this.router.navigateByUrl(path);
      }
    } else if (event.key === 'g') {
      this.awaitingSecondKey = true;
      this.secondKeyTimer = setTimeout(() => (this.awaitingSecondKey = false), SECOND_KEY_MS);
    } else if (event.key === '/') {
      event.preventDefault();
      this.search.focus();
    } else if (event.key === '?') {
      event.preventDefault();
      this.openList();
    }
  }

  private applies(event: KeyboardEvent): boolean {
    const hasModifier = event.ctrlKey || event.altKey || event.metaKey;

    if (!this.setting.enabled() || event.defaultPrevented || hasModifier) {
      return false;
    }

    const isSurfaceOpen = this.document.querySelector(
      '[role="dialog"], [role="alertdialog"], [aria-modal="true"]',
    );

    return !isSurfaceOpen && !isTypingTarget(event.target);
  }
}

export function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }

  if (target instanceof HTMLInputElement) {
    return !NOT_TYPED_IN.has(target.type);
  }

  return (
    target.closest(
      'textarea, select, [contenteditable]:not([contenteditable="false"]), [role="textbox"], [role="combobox"]',
    ) !== null
  );
}
