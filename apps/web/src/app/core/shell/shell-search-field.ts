import {
  Component,
  DestroyRef,
  ElementRef,
  afterNextRender,
  inject,
  input,
  viewChild,
} from '@angular/core';

import { Icon } from '../../shared/ui/icon/icon';
import { ShellSearch } from './shell-search';
import { Viewport } from './viewport';

/** "Search or ask". Its text and what Enter does come from `ShellSearch`. */
@Component({
  selector: 'app-shell-search-field',
  imports: [Icon],
  template: `
    <label class="search">
      <app-icon name="search" />

      <input
        #field
        type="search"
        aria-label="Search your library"
        maxlength="200"
        [placeholder]="
          short() || viewport.isPhone() ? 'Search or ask' : 'Search or ask about your models'
        "
        [value]="search.text()"
        (input)="search.setText(field.value)"
        (keydown.enter)="search.submit()"
        (keydown.escape)="escape($event)"
      />

      @if (search.text()) {
        <button
          type="button"
          class="flex border-0 bg-transparent p-1 max-md:size-11 max-md:items-center max-md:justify-center"
          [attr.aria-label]="viewport.isPhone() ? 'Clear' : 'Clear search'"
          (click)="search.clear(); field.focus()"
        >
          <app-icon name="x" />
        </button>
      } @else if (!viewport.isPhone()) {
        <kbd aria-hidden="true">/</kbd>
      }
    </label>
  `,
  host: { class: 'block min-w-0' },
})
export class ShellSearchField {
  /** The narrowest desktop header has no room for the long placeholder. */
  readonly short = input(false);

  protected readonly search = inject(ShellSearch);

  protected readonly viewport = inject(Viewport);

  private readonly field = viewChild.required<ElementRef<HTMLInputElement>>('field');

  constructor() {
    const destroyRef = inject(DestroyRef);

    afterNextRender(() => {
      destroyRef.onDestroy(this.search.register(this.field().nativeElement));
    });
  }

  /** Escape empties the field; a second Escape leaves it. */
  protected escape(event: Event): void {
    event.preventDefault();

    if (this.search.text()) {
      this.search.clear();
    } else {
      this.field().nativeElement.blur();
    }
  }
}
