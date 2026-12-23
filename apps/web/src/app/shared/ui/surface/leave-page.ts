import { DOCUMENT, Component, DestroyRef, ElementRef, Injectable, inject } from '@angular/core';
import { CanDeactivateFn, Router } from '@angular/router';

import { SessionStore } from '../../../core/auth/session-store';
import { isField } from './first-focus';
import { injectSurface } from './open-surface';
import { SurfaceFrame, SurfaceMain, SurfaceOther } from './surface-frame';
import { SurfaceRef } from './surface-types';
import { Surfaces } from './surfaces';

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

/** Something that can hold changes nobody saved yet: a form, or a page with its own fields. */
export interface UnsavedWork {
  /** What would be lost, as a sentence; null when nothing changed. */
  sentence: () => string | null;

  /** Where "Keep editing" goes back to. */
  lastField: () => HTMLElement | null;

  /** After "Discard changes": puts the loaded values back. */
  discard?: () => void;
}

interface Question {
  /** The navigation that asked; null for something else, such as signing out. */
  navigation: number | null;

  /** True when the owner lets the changes go. */
  answer: Promise<boolean>;

  dialog: SurfaceRef<true>;
}

/** Knows all changes on the page and asks before they are lost (P7.10, P19). */
@Injectable({ providedIn: 'root' })
export class UnsavedChanges {
  private readonly surfaces = inject(Surfaces);

  private readonly window = inject(DOCUMENT).defaultView;

  private works: readonly UnsavedWork[] = [];

  private question: Question | null = null;

  private readonly askBrowser = (event: BeforeUnloadEvent) => {
    if (this.sentence() !== null) {
      event.preventDefault();
    }
  };

  constructor() {
    inject(DestroyRef).onDestroy(() => this.listenForClosingTab(false));
  }

  /** Returns the function that takes the registration back. */
  register(work: UnsavedWork): () => void {
    this.works = [...this.works, work];
    this.listenForClosingTab(true);

    return () => {
      this.works = this.works.filter((other) => other !== work);
      this.listenForClosingTab(this.works.length > 0);
    };
  }

  /** "You changed the name of Black E.", for everything that changed; null without changes. */
  sentence(): string | null {
    const sentences = this.works.map((work) => work.sentence()).filter((text) => text !== null);

    return sentences.length ? sentences.join(' ') : null;
  }

  /**
   * True when there is nothing to lose or the owner discards it. Several guards of one navigation
   * share the question; any other request while it stands, such as a second Back, means Keep editing.
   */
  confirmLeaving(navigation: number | null = null): Promise<boolean> {
    const asked = this.question;

    if (asked && navigation !== null && asked.navigation === navigation) {
      return asked.answer;
    }

    if (asked?.dialog.isOpen()) {
      asked.dialog.close();
      return Promise.resolve(false);
    }

    const sentence = this.sentence();

    if (sentence === null) {
      return Promise.resolve(true);
    }

    const dialog = this.surfaces.open<LeavePage, string, true>(LeavePage, {
      kind: 'dialog',
      title: 'Leave without saving?',
      data: sentence,
      origin: this.lastField() ?? undefined,
      ignoreOutsideClick: true,
    });
    const answer = dialog.closed.then((hasDiscarded) => {
      if (hasDiscarded) {
        this.works.forEach((work) => work.discard?.());
      }

      return hasDiscarded === true;
    });

    this.question = { navigation, answer, dialog };

    return answer;
  }

  private lastField(): HTMLElement | null {
    const fields = this.works
      .filter((work) => work.sentence() !== null)
      .map((work) => work.lastField());

    return fields.filter((field) => field?.isConnected).at(-1) ?? null;
  }

  /** Only while needed: with this listener a browser can't keep the page ready for Back. */
  private listenForClosingTab(isNeeded: boolean): void {
    this.window?.removeEventListener('beforeunload', this.askBrowser);

    if (isNeeded) {
      this.window?.addEventListener('beforeunload', this.askBrowser);
    }
  }
}

/** Asks before the page and its changes go away. The shell puts it on every page. */
export const leavePageGuard: CanDeactivateFn<unknown> = () => {
  const session = inject(SessionStore).state();

  // Without a session the page has to go. A form keeps its own draft until after the sign-in.
  if (session === 'signed_out' || session === 'setup_required') {
    return true;
  }

  return inject(UnsavedChanges).confirmLeaving(inject(Router).currentNavigation()?.id);
};

/**
 * For a page with fields of its own; a form made with `createEditForm` does this by itself. Call in
 * an injection context. The text says what changed and what stays, or is null without changes:
 * "You changed the time to swap a plate. New plans keep using the old time."
 */
export function protectChanges(sentence: () => string | null): void {
  const document = inject(DOCUMENT);
  const page = inject<ElementRef<HTMLElement>>(ElementRef, { optional: true })?.nativeElement;
  let lastField: HTMLElement | null = null;

  const rememberField = ({ target }: FocusEvent) => {
    // The search in the header is a field too, but not one of this page.
    const isOnPage = target instanceof HTMLElement && (!page || page.contains(target));

    if (isOnPage && isField(target)) {
      lastField = target;
    }
  };
  const unregister = inject(UnsavedChanges).register({ sentence, lastField: () => lastField });

  document.addEventListener('focusin', rememberField);

  inject(DestroyRef).onDestroy(() => {
    unregister();
    document.removeEventListener('focusin', rememberField);
  });
}
