import { RememberedPlace } from '../surface/focus-return';

export interface ToastAction {
  /** "Undo", "Open", "Try again", "Open Activity" */
  label: string;

  /** The toast closes first; show another one with what came of it. */
  run: () => void | Promise<unknown>;

  /** The toast stays, and the button is busy until `run` settles: "Check again". */
  staysOpen?: boolean;
}

export interface ToastOptions {
  action?: ToastAction;
  secondary?: ToastAction;

  /**
   * The item it is about: the focus goes there when it was inside the toast, or to a row beside it
   * when it is gone. Its place is remembered now, so show the toast in the same turn as the change
   * that removes the row. If the row may already have left the page, as after waiting for an
   * answer, call `rememberPlace(control)` before that and give the result here.
   */
  about?: HTMLElement | RememberedPlace;

  /** The "No answer" toast that this is the result of: it takes its place at once. */
  inPlaceOf?: number | null;

  /** What was done to what, so that an error can be closed once the same thing works. */
  subject?: string;
}

/**
 * - `error`: the server said no.
 * - `no-answer`: nobody knows yet whether it worked.
 * - `unsaved`: something typed isn't saved. It is there whenever no other toast is.
 */
export type ToastTone = 'success' | 'error' | 'no-answer' | 'unsaved';

export interface Toast {
  id: number;
  tone: ToastTone;
  text: string;
  action?: ToastAction;
  secondary?: ToastAction;
  place: RememberedPlace | null;
  subject?: string;

  /** The close button and Escape ask this instead of closing. */
  askToClose?: () => void;
}
