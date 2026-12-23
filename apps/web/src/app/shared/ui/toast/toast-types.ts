import { RememberedPlace } from '../surface/focus-return';

export interface ToastAction {
  /** "Undo", "Open", "Try again", "Open Activity" */
  label: string;

  /** The toast closes first; show another one with what came of it. */
  run: () => void;
}

export interface ToastOptions {
  action?: ToastAction;

  /**
   * The item it is about: the focus goes there when it was inside the toast, or to a row beside it
   * when it is gone. Its place is remembered now, so show the toast in the same turn as the change
   * that removes the row. If the row may already have left the page, as after waiting for an
   * answer, call `rememberPlace(control)` before that and give the result here.
   */
  about?: HTMLElement | RememberedPlace;
}

export interface Toast {
  id: number;
  tone: 'success' | 'error';
  text: string;
  action?: ToastAction;
  place: RememberedPlace | null;
}
