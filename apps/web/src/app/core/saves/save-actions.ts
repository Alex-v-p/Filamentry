import { DOCUMENT, Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import { RememberedPlace, keepFocusNear } from '../../shared/ui/surface/focus-return';
import { ToastAction } from '../../shared/ui/toast/toast-types';
import { Toasts } from '../../shared/ui/toast/toasts';
import { ApiProblem } from '../api/problem';
import { PendingSaves } from './pending-saves';
import { SaveOutcome } from './save-outcomes';
import { SaveEnd } from './tracked-save';

/** What the toast says once it worked. */
export interface ActionDone {
  /** "Fan guard archived" */
  text: string;

  /** The action behind "Undo". */
  undo?: SaveAction<unknown>;
}

/** A change without a form: from a menu, a list, or Undo. */
export interface SaveAction<Result> {
  /** What it does to what, after "No answer about": "archiving Fan guard". */
  doing: string;

  /** Tells one thing from another, when `doing` is the same for several. Default: `doing`. */
  subject?: string;

  /** "Fan guard isn’t archived.", "Couldn’t undo this." The reason follows it. */
  notDone: string;

  send: (idempotencyKey: string) => Observable<Result>;

  /**
   * Turns the stored answer that a look-up found into a result for `done`. Needed when `done` uses
   * the result: for an action on several items (`of(result)`, for `readItemAnswers`), or for an ID
   * or version that Undo needs. The stored answer can be empty or only an ID: read the rest afresh.
   */
  readStored?: (result: SaveOutcome['result']) => Observable<Result | null>;

  /**
   * It worked: refresh what is on screen and say what the toast says, or nothing when the new state
   * shows it. The result is null when only the look-up knows that it worked and `readStored` is
   * missing or found nothing.
   */
  done: (result: Result | null) => ActionDone | void;

  /** Nothing was changed. The toast says it already. */
  refused?: (problem: ApiProblem) => void;

  /** Instead of "Try again", such as "Open Activity" after an Undo. */
  refusedAction?: ToastAction;

  /** The item it is about, for the focus. See `ToastOptions`. */
  about?: HTMLElement | RememberedPlace;
}

/** What is known when the first try is over. */
export type ActionOutcome = 'done' | 'refused' | 'no_answer';

/**
 * Runs actions without a form, each with a key of its own, and reports them in toasts: P8.2 when it
 * worked, P8.4 or P8.5 when the server said no, and P8.13 while nobody knows. An action on several
 * items is one action: one request with the list, whose answer `readItemAnswers` can read.
 */
@Injectable({ providedIn: 'root' })
export class SaveActions {
  private readonly pending = inject(PendingSaves);

  private readonly toasts = inject(Toasts);

  private readonly document = inject(DOCUMENT);

  async run<Result>(action: SaveAction<Result>): Promise<ActionOutcome> {
    this.keepFocus(action.about);

    const save = this.pending.start<Result | null>({
      send: action.send,
      readSaved: action.readStored,
    });
    const end = await save.send();

    if (end) {
      return this.report(action, end, null);
    }

    // Let go of while its try was still on its way: signed out, or the app closed.
    if (save.isForgotten) {
      return 'no_answer';
    }

    const toastId = this.toasts.noAnswer(`No answer about ${action.doing}. It may have worked.`, {
      action: {
        label: 'Check again',
        staysOpen: true,
        run: () => this.pending.lookUp(save),
      },
      about: action.about,
    });

    void save.ended.then((later) => this.report(action, later, toastId));

    return 'no_answer';
  }

  /**
   * The change may take the control that asked for it off the page, such as "Put back" on a row.
   * A control in a menu or dialog is left to that surface, which returns the focus itself.
   */
  private keepFocus(about: SaveAction<unknown>['about']): void {
    const control = about instanceof HTMLElement ? about : this.document.activeElement;
    const isOnPage =
      control instanceof HTMLElement &&
      control !== this.document.body &&
      !control.closest('.cdk-overlay-container');

    if (isOnPage) {
      keepFocusNear(control);
    }
  }

  /** `toastId` is the "No answer" that this result takes the place of. */
  private report<Result>(
    action: SaveAction<Result>,
    end: SaveEnd<Result | null>,
    toastId: number | null,
  ): ActionOutcome {
    const { about, subject = action.doing } = action;

    if (end.kind === 'refused' || end.kind === 'closed') {
      this.toasts.error(`${action.notDone} ${end.problem.detail}`, {
        action: action.refusedAction ?? { label: 'Try again', run: () => void this.run(action) },
        about,
        subject,
        inPlaceOf: toastId,
      });
      action.refused?.(end.problem);

      return 'refused';
    }

    this.toasts.worked(subject);

    const done = action.done(end.kind === 'done' ? end.saved : null);
    const undo = done?.undo;

    if (done) {
      this.toasts.success(done.text, {
        action: undo && { label: 'Undo', run: () => void this.run(undo) },
        about,
        inPlaceOf: toastId,
      });
    } else if (toastId !== null) {
      this.toasts.close(toastId);
    }

    return 'done';
  }
}
