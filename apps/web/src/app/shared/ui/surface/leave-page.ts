import {
  DOCUMENT,
  Component,
  DestroyRef,
  ElementRef,
  Injectable,
  inject,
  signal,
} from '@angular/core';
import { CanDeactivateFn, Router } from '@angular/router';

import { SessionStore } from '../../../core/auth/session-store';
import { Button } from '../button/button';
import { isField } from './first-focus';
import { injectSurface } from './open-surface';
import { SurfaceFrame, SurfaceMain, SurfaceOther } from './surface-frame';
import { Surfaces } from './surfaces';
import {
  ExtraChoice,
  LeaveQuestion,
  UnsavedWork,
  UnsavedWorks,
  runExtraChoice,
  sentenceOf,
} from './unsaved-works';

interface LeaveData {
  sentence: string;

  extraChoice: ExtraChoice | undefined;
}

/** `saved` is the third button, after which nothing is put back. */
type LeaveResult = 'discard' | 'saved';

@Component({
  selector: 'app-leave-page',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <p>{{ surface.data.sentence }}</p>

      @if (surface.data.extraChoice; as choice) {
        <button surfaceOther appButton [saving]="isRunning()" (click)="choose(choice)">
          {{ choice.label }}
        </button>
      }

      <button
        surfaceOther
        type="button"
        class="btn"
        [attr.aria-disabled]="surface.saving() || null"
        (click)="discard()"
      >
        Discard changes
      </button>

      <button
        surfaceMain
        type="button"
        class="btn pri"
        data-surface-focus
        [attr.aria-disabled]="surface.saving() || null"
        (click)="surface.requestClose()"
      >
        Keep editing
      </button>
    </app-surface-frame>
  `,
})
class LeavePage {
  protected readonly surface = injectSurface<LeaveData, LeaveResult>();

  protected readonly isRunning = signal(false);

  protected discard(): void {
    if (!this.surface.saving()) {
      this.surface.close('discard');
    }
  }

  protected async choose(choice: ExtraChoice): Promise<void> {
    if (this.isRunning()) {
      return;
    }

    this.isRunning.set(true);
    this.surface.setSaving(true);

    const mayLeave = await runExtraChoice(choice);

    this.isRunning.set(false);
    this.surface.setSaving(false);
    // Does nothing when the question was closed meanwhile.
    this.surface.close(mayLeave ? 'saved' : undefined);
  }
}

interface Leaving {
  /** The navigation that asked; null for something else, such as signing out. */
  navigation: number | null;

  /** True when the owner lets all changes go. */
  answer: Promise<boolean>;
}

/** Knows all changes on the screen and asks before they are lost (P7.10, P19). */
@Injectable({ providedIn: 'root' })
export class UnsavedChanges {
  private readonly surfaces = inject(Surfaces);

  private readonly works = inject(UnsavedWorks);

  private leaving: Leaving | null = null;

  /** What is asked right now. */
  private question: LeaveQuestion | null = null;

  /** Returns the function that takes the registration back. */
  register(work: UnsavedWork): () => void {
    return this.works.register(work);
  }

  /** "You changed the name of Black E.", for everything that changed; null without changes. */
  sentence(): string | null {
    return sentenceOf(this.works.changed());
  }

  /** For signing out: lets every change go, so that no form keeps a draft of it. */
  discardAll(): void {
    this.works.discardAll();
  }

  /**
   * True when there is nothing to lose or the owner discards it. Several guards of one navigation
   * share the question; any other request while it stands, such as a second Back, means Keep editing.
   */
  confirmLeaving(navigation: number | null = null): Promise<boolean> {
    if (this.leaving && navigation !== null && this.leaving.navigation === navigation) {
      return this.leaving.answer;
    }

    if (this.question?.isOpen()) {
      this.question.keepEditing();
      return Promise.resolve(false);
    }

    if (this.sentence() === null) {
      return Promise.resolve(true);
    }

    const answer = this.askEverywhere();

    this.leaving = { navigation, answer };

    return answer;
  }

  /** Surfaces first, from front to back, each in its own frame; then the page under them. */
  private async askEverywhere(): Promise<boolean> {
    // A form in a box that isn't on the screen can't ask there; the dialog below asks for it.
    const inSurfaces = this.works
      .changed()
      .filter((work) => work.ask && work.surface && this.surfaces.holds(work.surface));

    for (const { surface, ask } of [...inSurfaces].reverse()) {
      if (!surface || !ask || !this.surfaces.uncover(surface)) {
        return false;
      }

      this.question = ask();

      if (!(await this.question.answer)) {
        return false;
      }
    }

    const onPage = this.works.changed();

    if (!onPage.length) {
      return true;
    }

    this.question = this.askInDialog(onPage);

    return this.question.answer;
  }

  private askInDialog(works: readonly UnsavedWork[]): LeaveQuestion {
    const lastField = works
      .map((work) => work.lastField())
      .filter((field) => field?.isConnected)
      .at(-1);
    const dialog = this.surfaces.open<LeavePage, LeaveData, LeaveResult>(LeavePage, {
      kind: 'dialog',
      title: 'Leave without saving?',
      data: {
        sentence: sentenceOf(works) ?? '',
        extraChoice: works.find((work) => work.extraChoice)?.extraChoice,
      },
      origin: lastField ?? undefined,
      ignoreOutsideClick: true,
    });

    return {
      answer: dialog.closed.then((result) => {
        if (result === 'discard') {
          works.forEach((work) => work.discard?.());
        }

        return result !== undefined;
      }),
      isOpen: dialog.isOpen,
      keepEditing: () => {
        // The third button's work decides first.
        if (!dialog.saving()) {
          dialog.close();
        }
      },
    };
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
