import { DOCUMENT, DestroyRef, Injectable, inject } from '@angular/core';

import type { OpenSurface } from './open-surface';

/**
 * A third button on the question, such as "Save figures" (M70). `run` resolves to true when the
 * window or page may now go, false to stay in it.
 */
export interface ExtraChoice {
  label: string;

  run: () => boolean | Promise<boolean>;
}

/** A run that fails is no reason to leave: the changes stay. */
export async function runExtraChoice(choice: ExtraChoice): Promise<boolean> {
  try {
    return await choice.run();
  } catch {
    return false;
  }
}

/** Something that can hold changes nobody saved yet: a form, or a page with its own fields. */
export interface UnsavedWork {
  /** What would be lost, as a sentence; null when nothing changed. */
  sentence: () => string | null;

  /** Where "Keep editing" goes back to. */
  lastField: () => HTMLElement | null;

  /** After "Discard changes": puts the loaded values back. */
  discard?: () => void;

  /** For a page; a surface gives it to its frame. */
  extraChoice?: ExtraChoice;

  /** The surface it is in; left out for a page. */
  surface?: OpenSurface | null;

  /**
   * Only for the frame of a surface, which speaks for all forms inside: shows its own question in
   * place of the buttons, so that everything typed stays on the screen.
   */
  ask?: () => LeaveQuestion;
}

/** The question whether changes may be lost, wherever it shows. */
export interface LeaveQuestion {
  /** True when the owner lets the changes go. */
  answer: Promise<boolean>;

  isOpen: () => boolean;

  keepEditing: () => void;
}

/**
 * Everything on the screen that can hold changes, on the page and in surfaces. `UnsavedChanges`
 * asks about it; this part is separate because the frame of a surface needs it too.
 */
@Injectable({ providedIn: 'root' })
export class UnsavedWorks {
  private readonly window = inject(DOCUMENT).defaultView;

  private works: readonly UnsavedWork[] = [];

  private readonly askBrowser = (event: BeforeUnloadEvent) => {
    if (this.changed().length) {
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

  /** What has changes now, without the forms that the frame of their surface speaks for. */
  changed(): readonly UnsavedWork[] {
    return this.works.filter((work) => !this.hasFrame(work) && work.sentence() !== null);
  }

  /** Puts the loaded values back everywhere, on the page and in surfaces. */
  discardAll(): void {
    this.works.filter((work) => work.sentence() !== null).forEach((work) => work.discard?.());
  }

  /** The changed forms inside the frame of this surface. */
  changedInside(surface: OpenSurface): readonly UnsavedWork[] {
    return this.works.filter(
      (work) => work.surface === surface && !work.ask && work.sentence() !== null,
    );
  }

  private hasFrame(work: UnsavedWork): boolean {
    return (
      !!work.surface &&
      !work.ask &&
      this.works.some((other) => !!other.ask && other.surface === work.surface)
    );
  }

  /** Only while needed: with this listener a browser can't keep the page ready for Back. */
  private listenForClosingTab(isNeeded: boolean): void {
    this.window?.removeEventListener('beforeunload', this.askBrowser);

    if (isNeeded) {
      this.window?.addEventListener('beforeunload', this.askBrowser);
    }
  }
}

/** The sentences of these works together; null when there are none. */
export function sentenceOf(works: readonly UnsavedWork[]): string | null {
  const sentences = works.map((work) => work.sentence()).filter((text) => text !== null);

  return sentences.length ? sentences.join(' ') : null;
}
