import { DOCUMENT, Component, DestroyRef, ElementRef, Injectable, inject } from '@angular/core';
import { CanDeactivateFn } from '@angular/router';

import { isField } from './first-focus';
import { injectSurface } from './open-surface';
import { SurfaceFrame, SurfaceMain, SurfaceOther } from './surface-frame';
import { SurfaceRef } from './surface-types';
import { Surfaces } from './surfaces';

/** What changed and what stays as it was, or null when there is nothing to lose. */
type Warning = () => string | null;

@Component({
  selector: 'app-leave-page',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <p>{{ surface.data }}</p>

      <button surfaceOther type="button" class="btn" (click)="surface.close(true)">
        Discard changes
      </button>

      <button
        surfaceMain
        type="button"
        class="btn pri"
        data-surface-focus
        (click)="surface.requestClose()"
      >
        Keep editing
      </button>
    </app-surface-frame>
  `,
})
class LeavePage {
  protected readonly surface = injectSurface<string, true>();
}

/** Knows the changes on the page and asks before they are lost. */
@Injectable({ providedIn: 'root' })
export class UnsavedChanges {
  private readonly surfaces = inject(Surfaces);

  private readonly warnings = new Set<Warning>();

  private lastField: HTMLElement | null = null;

  private question: SurfaceRef<true> | null = null;

  add(warning: Warning): () => void {
    this.warnings.add(warning);

    return () => this.warnings.delete(warning);
  }

  rememberField(target: EventTarget | null): void {
    if (target instanceof HTMLElement && isField(target)) {
      this.lastField = target;
    }
  }

  /** The first thing that would be lost, in words. */
  current(): string | null {
    for (const warning of this.warnings) {
      const text = warning();

      if (text !== null) {
        return text;
      }
    }

    return null;
  }

  /** True when there is nothing to lose or the owner discards it. Also for signing out. */
  async confirmLeaving(): Promise<boolean> {
    if (this.question) {
      // Going back while the question stands means Keep editing.
      this.question.close();
      return false;
    }

    const text = this.current();

    if (text === null) {
      return true;
    }

    const lastField = this.lastField?.isConnected ? this.lastField : undefined;

    this.question = this.surfaces.open<LeavePage, string, true>(LeavePage, {
      kind: 'dialog',
      title: 'Leave without saving?',
      data: text,
      origin: lastField,
      ignoreOutsideClick: true,
    });

    const hasDiscarded = await this.question.closed;

    this.question = null;

    return hasDiscarded === true;
  }
}

/** For the routes of pages that call `protectChanges`. */
export const leavePageGuard: CanDeactivateFn<unknown> = () =>
  inject(UnsavedChanges).confirmLeaving();

/**
 * Asks before the changes of this page are lost, also when the tab closes. Call in an injection
 * context, and put `leavePageGuard` on the route. The text says what changed and what stays:
 * "You changed the time to swap a plate. New plans keep using the old time."
 */
export function protectChanges(warning: Warning): void {
  const changes = inject(UnsavedChanges);
  const document = inject(DOCUMENT);
  const window = document.defaultView;

  const askBrowser = (event: BeforeUnloadEvent) => {
    if (warning() !== null) {
      event.preventDefault();
    }
  };
  const page = inject<ElementRef<HTMLElement>>(ElementRef, { optional: true })?.nativeElement;
  const rememberField = (event: FocusEvent) => {
    // The search in the header is a field too, but not one of this form.
    if (!page || page.contains(event.target as Node)) {
      changes.rememberField(event.target);
    }
  };
  const remove = changes.add(warning);

  window?.addEventListener('beforeunload', askBrowser);
  document.addEventListener('focusin', rememberField);

  inject(DestroyRef).onDestroy(() => {
    remove();
    window?.removeEventListener('beforeunload', askBrowser);
    document.removeEventListener('focusin', rememberField);
  });
}
