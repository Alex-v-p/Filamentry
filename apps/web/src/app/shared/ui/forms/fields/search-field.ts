import {
  Component,
  DestroyRef,
  ElementRef,
  booleanAttribute,
  inject,
  input,
  model,
  output,
  viewChild,
} from '@angular/core';

import { Icon } from '../../icon/icon';
import { ErrorText } from './field-frame';
import { nextId } from './next-id';

const SEARCH_AFTER_MS = 250;

/**
 * A search with its icon, X and states (P1). `searched` says the text 250 ms after typing, and at
 * once on Enter and on clearing.
 */
@Component({
  selector: 'app-search-field',
  imports: [ErrorText, Icon],
  host: { class: 'block' },
  template: `
    <div class="input gap-2" role="search">
      <app-icon name="search" />

      <input
        #control
        type="text"
        enterkeyhint="search"
        autocomplete="off"
        [value]="value()"
        [placeholder]="placeholder()"
        [attr.aria-label]="label()"
        [attr.aria-describedby]="error() ? textId : null"
        (input)="onInput(control.value)"
        (keydown.enter)="search()"
        (keydown.escape)="onEscape($event)"
      />

      @if (busy()) {
        <span class="spin" role="status" aria-label="Loading"></span>
      } @else if (value()) {
        <button
          type="button"
          class="-mr-3.5 grid h-10.5 w-11 flex-none place-items-center"
          aria-label="Clear search"
          (click)="clear()"
        >
          <app-icon name="x" />
        </button>
      }
    </div>

    @if (error()) {
      <app-error-text class="mt-1.5" [id]="textId">{{ error() }}</app-error-text>
    }
  `,
})
export class SearchField {
  readonly value = model('');

  readonly label = input('Search');

  readonly placeholder = input('Search');

  readonly busy = input(false, { transform: booleanAttribute });

  readonly error = input<string | null>(null);

  readonly searched = output<string>();

  protected readonly textId = `${nextId('search')}-text`;

  private readonly control = viewChild.required<ElementRef<HTMLInputElement>>('control');

  private timer: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    inject(DestroyRef).onDestroy(() => clearTimeout(this.timer));
  }

  focus(options?: FocusOptions): void {
    this.control().nativeElement.focus(options);
  }

  protected onInput(text: string): void {
    this.value.set(text);
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.search(), SEARCH_AFTER_MS);
  }

  protected search(): void {
    clearTimeout(this.timer);
    this.searched.emit(this.value());
  }

  protected clear(): void {
    this.value.set('');
    this.search();
    this.focus();
  }

  /** The first Escape empties the search, the next one leaves the field. */
  protected onEscape(event: Event): void {
    event.stopPropagation();

    if (this.value()) {
      this.clear();
    } else {
      this.control().nativeElement.blur();
    }
  }
}
