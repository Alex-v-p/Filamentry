export interface ToastAction {
  /** "Undo", "Open", "Try again", "Open Activity" */
  label: string;

  /** The toast closes first; show another one with what came of it. */
  run: () => void;
}

export interface ToastOptions {
  action?: ToastAction;

  /** The item it is about: the focus goes there when it was inside the toast. */
  about?: HTMLElement;
}

export interface Toast extends ToastOptions {
  id: number;
  tone: 'success' | 'error';
  text: string;
}
