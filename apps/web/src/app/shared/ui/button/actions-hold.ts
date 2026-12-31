import { Signal } from '@angular/core';

/**
 * Provided by what holds actions that need a selection. A button asks it, so that "nothing
 * selected" and the button's own `unavailable` never write over each other.
 */
export abstract class ActionsHold {
  /** The id of the text that says why the actions wait; null while they don't. */
  abstract readonly waitReasonId: Signal<string | null>;
}
