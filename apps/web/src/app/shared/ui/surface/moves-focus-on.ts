import { DOCUMENT, Directive, ElementRef, inject, input } from '@angular/core';

import { keepFocusNear } from './focus-return';

/**
 * For a button that its own click takes off the page, such as "Clear all" or "Try again": without
 * this the focus would fall to the page body. It moves once the button is really gone, so a change
 * that is refused moves nothing.
 *
 *     <button appMovesFocusOn (click)="clearAll()">Clear all</button>
 *     <button appMovesFocusOn="[data-filter]" (click)="remove()">Remove</button>
 *
 * The focus goes to what the selector finds by then. Without one, or when it finds nothing: the
 * next row, else the previous row, else the heading above the button, else the page's title.
 *
 * Not needed for what `SaveActions` runs, nor for a button that opens a surface or stands in one
 * that closes: those keep the focus themselves.
 */
@Directive({ selector: '[appMovesFocusOn]', host: { '(click)': 'follow()' } })
export class MovesFocusOn {
  readonly next = input('', { alias: 'appMovesFocusOn' });

  private readonly document = inject(DOCUMENT);

  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  protected follow(): void {
    // On a component with a button inside, such as a filter chip, it is that button that goes.
    const focused = this.document.activeElement;
    const isInside = focused instanceof HTMLElement && this.host.contains(focused);

    keepFocusNear(isInside ? focused : this.host, this.next());
  }
}
