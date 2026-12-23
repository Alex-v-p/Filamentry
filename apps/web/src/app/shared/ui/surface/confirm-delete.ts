import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  signal,
} from '@angular/core';
import { Observable, from } from 'rxjs';

import { PendingSaves } from '../../../core/saves/pending-saves';
import { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import { Button } from '../button/button';
import { Icon } from '../icon/icon';
import { Toasts } from '../toast/toasts';
import { injectSurface } from './open-surface';
import { SurfaceFrame, SurfaceMain, SurfaceOther, SurfaceProblem } from './surface-frame';
import { SurfaceOpener, SurfaceRef } from './surface-types';

const NAMES_SHOWN = 5;

export interface DeleteOptions {
  /** "Delete 3 files?" */
  title: string;

  /** What goes: up to 5 are shown, then "and 3 more". */
  names: readonly string[];

  /** What stays, and that it can't be undone. */
  consequence: string;

  /** "Keep files" */
  keep: string;

  /** "Delete 3 files" */
  delete: string;

  /** Deletes all of it or nothing. Send the key along, so that a second try is the same delete. */
  run: (idempotencyKey: string) => Promise<unknown> | Observable<unknown>;

  /** While nobody knows: "The files may be gone." */
  mayBeGone?: string;

  /** After the dialog was closed and nothing was deleted: "The 3 files are still there." */
  stillThere?: string;

  /** It turns out to be deleted after the dialog was closed without an answer: refresh and say so. */
  deletedLater?: () => void;

  origin?: HTMLElement;
}

interface DeleteData {
  options: DeleteOptions;

  /** The same question again, after the dialog was closed. */
  openAgain: () => void;
}

@Component({
  selector: 'app-confirm-delete',
  imports: [Button, Icon, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [problem]="problem()">
      @if (names.length) {
        <ul class="col g4">
          @for (name of names; track $index) {
            <li class="break-words">{{ name }}</li>
          }

          @if (moreCount > 0) {
            <li>and {{ moreCount }} more</li>
          }
        </ul>
      }

      @if (!problem()) {
        <p class="m">{{ options.consequence }}</p>
      }

      <button
        appButton
        surfaceOther
        data-surface-focus
        [unavailable]="surface.saving()"
        (click)="surface.requestClose()"
      >
        {{ unanswered() ? 'Close' : options.keep }}
      </button>

      <!-- One element for both, because the frame takes only one main button. -->
      <span surfaceMain class="contents">
        @if (unanswered()) {
          <button
            appButton
            kind="primary"
            data-check-again
            [saving]="checking()"
            [busyText]="null"
            (click)="checkAgain()"
          >
            <app-icon name="reset" />
            Check again
          </button>
        } @else {
          <button
            appButton
            kind="danger"
            busyText="Deleting"
            [saving]="surface.saving()"
            (click)="delete()"
          >
            {{ options.delete }}
          </button>
        }
      </span>
    </app-surface-frame>
  `,
})
class ConfirmDelete {
  protected readonly surface = injectSurface<DeleteData, true>();

  protected readonly options = this.surface.data.options;

  protected readonly names = this.options.names.slice(0, NAMES_SHOWN);

  protected readonly moreCount = this.options.names.length - this.names.length;

  /** The delete that got no answer: nobody knows whether it worked. */
  protected readonly unanswered = signal<TrackedSave<unknown> | null>(null);

  protected readonly checking = signal(false);

  protected readonly problem = computed<SurfaceProblem | null>(() => {
    if (this.surface.saving()) {
      return null;
    }

    return this.unanswered() ? this.noAnswer : this.refusal();
  });

  private readonly noAnswer: SurfaceProblem = {
    title: 'No answer. It may have worked.',
    text: `${mayBeGoneText(this.options)} Filamentry looks it up as soon as the server answers.`,
    tone: 'no-answer',
  };

  private readonly refusal = signal<SurfaceProblem | null>(null);

  private readonly pending = inject(PendingSaves);

  private readonly toasts = inject(Toasts);

  private readonly injector = inject(Injector);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  protected async delete(): Promise<void> {
    if (this.surface.saving()) {
      return;
    }

    const save = this.pending.start({ send: (key) => from(this.options.run(key)) });

    void save.ended.then((end) => this.settle(end));

    this.refusal.set(null);
    this.surface.setSaving(true);

    const end = await save.send();

    this.surface.setSaving(false);

    if (!end) {
      this.unanswered.set(save);
      this.focusAfterRender('[data-check-again]');
    }
  }

  protected async checkAgain(): Promise<void> {
    const save = this.unanswered();

    if (!save || this.checking()) {
      return;
    }

    this.checking.set(true);
    await this.pending.lookUp(save);
    this.checking.set(false);
  }

  /** The result is known, at once or by a look-up. */
  private settle(end: SaveEnd<unknown>): void {
    const isOpen = this.surface.isOpen();
    const wasUnanswered = this.unanswered() !== null;

    this.unanswered.set(null);

    if (end.kind === 'done' || end.kind === 'removed') {
      if (isOpen) {
        this.surface.close(true);
      } else {
        this.options.deletedLater?.();
      }

      return;
    }

    if (!isOpen) {
      this.toasts.error(`${stillThereText(this.options)} ${end.problem.detail}`, {
        action: { label: 'Open again', run: this.surface.data.openAgain },
      });
      return;
    }

    // "Never seen" after no answer: simply the question again. Otherwise it says why.
    const isQuestionBack = end.kind === 'closed' && wasUnanswered;

    this.refusal.set(
      isQuestionBack
        ? null
        : { title: 'Nothing was deleted', text: end.problem.detail, tone: 'refused' },
    );

    if (wasUnanswered) {
      this.focusAfterRender('[data-surface-focus]');
    }
  }

  /** The button that had the focus has made way for another one. */
  private focusAfterRender(selector: string): void {
    afterNextRender(() => this.element.querySelector<HTMLElement>(selector)?.focus(), {
      injector: this.injector,
    });
  }
}

function mayBeGoneText({ mayBeGone, names }: DeleteOptions): string {
  return mayBeGone ?? (names.length > 1 ? 'They may be gone.' : 'It may be gone.');
}

function stillThereText({ stillThere, names }: DeleteOptions): string {
  return (
    stillThere ?? (names.length === 1 ? `${names[0]} is still there.` : 'Nothing was deleted.')
  );
}

/**
 * Asks before something is deleted for good; never for what can be undone. The focus starts on
 * Keep and a click outside does nothing. Closes with `true` once it is deleted. Closed without an
 * answer, the look-up goes on: then `deletedLater` runs, or a toast says that nothing is gone.
 */
export function confirmDelete(surfaces: SurfaceOpener, options: DeleteOptions): SurfaceRef<true> {
  return surfaces.open<ConfirmDelete, DeleteData, true>(ConfirmDelete, {
    kind: 'dialog',
    title: options.title,
    origin: options.origin,
    data: { options, openAgain: () => void confirmDelete(surfaces, options) },
    ignoreOutsideClick: true,
  });
}
