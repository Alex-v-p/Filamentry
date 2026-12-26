/**
 * For a button whose own step of the address takes it off the page, such as "Go back to saved" or
 * "Remove filter": without this the focus would fall to the page body.
 */
import { keepFocusNear } from '../../../shared/ui/surface/focus-return';

/**
 * Takes the step. When the button goes, the focus moves to the button of the next row, else to
 * the title.
 */
export function removeByStep(event: Event, step: () => Promise<unknown>): void {
  keepFocusNear(event.currentTarget as HTMLElement);
  void step();
}
