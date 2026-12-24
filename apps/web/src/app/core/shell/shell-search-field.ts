import { _IdGenerator } from '@angular/cdk/a11y';
import {
  Component,
  DestroyRef,
  ElementRef,
  afterNextRender,
  computed,
  inject,
  input,
  linkedSignal,
  signal,
  viewChild,
} from '@angular/core';

import { Icon } from '../../shared/ui/icon/icon';
import { SearchListbox } from './search-listbox';
import { SEARCH_SUGGESTIONS, SearchRow } from './search-suggestions';
import { ShellSearch } from './shell-search';
import { Viewport } from './viewport';

/** The width of the list on a computer, and the room it keeps to the side (docs/design/D1.md). */
const LIST_WIDTH = 480;

const SIDE_ROOM = 24;

/**
 * "Search or ask": a combobox. Its text and what Enter does come from `ShellSearch`, its list
 * from `SEARCH_SUGGESTIONS`.
 */
@Component({
  selector: 'app-shell-search-field',
  imports: [Icon, SearchListbox],
  templateUrl: './shell-search-field.html',
  host: { class: 'block min-w-0' },
})
export class ShellSearchField {
  /** The narrowest desktop header has no room for the long placeholder. */
  readonly short = input(false);

  protected readonly search = inject(ShellSearch);

  protected readonly viewport = inject(Viewport);

  protected readonly suggestions = inject(SEARCH_SUGGESTIONS);

  protected readonly listId = inject(_IdGenerator).getId('search-list-');

  private readonly field = viewChild.required<ElementRef<HTMLInputElement>>('field');

  private readonly box = viewChild.required<ElementRef<HTMLElement>>('box');

  protected readonly isOpen = signal(false);

  protected readonly isFullScreen = computed(() => this.isOpen() && this.viewport.isPhone());

  protected readonly shiftLeft = signal(0);

  private readonly choices = computed(() =>
    this.suggestions
      .list()
      .groups.flatMap((group) => group.rows)
      .filter((row) => row.run || row.searchFor !== undefined),
  );

  /** Another list, another set of rows: nothing is marked in it. */
  protected readonly markedId = linkedSignal<string, string | null>({
    source: () =>
      this.choices()
        .map((row) => row.id)
        .join(),
    computation: () => null,
  });

  protected readonly activeDescendant = computed(() => {
    const markedId = this.markedId();

    return this.isOpen() && markedId ? `${this.listId}-${markedId}` : null;
  });

  constructor() {
    const destroyRef = inject(DestroyRef);

    afterNextRender(() => {
      destroyRef.onDestroy(this.search.register(this.field().nativeElement));
    });
  }

  protected open(): void {
    if (this.isOpen()) {
      return;
    }

    const left = this.box().nativeElement.getBoundingClientRect().left;

    this.shiftLeft.set(Math.min(0, window.innerWidth - SIDE_ROOM - LIST_WIDTH - left));
    this.isOpen.set(true);
    this.suggestions.opened(this.search.text());
  }

  protected close(): void {
    this.isOpen.set(false);
    this.markedId.set(null);
  }

  protected leave(): void {
    this.close();
    this.field().nativeElement.blur();
  }

  protected type(words: string): void {
    this.search.setText(words);
    this.markedId.set(null);

    if (this.isOpen()) {
      this.suggestions.typed(words);
    } else {
      this.open();
    }
  }

  /** The cross keeps the focus. A computer goes back to the list of models, a phone stays. */
  protected clear(): void {
    const staysOpen = this.isFullScreen();

    this.search.clear();
    this.field().nativeElement.focus();

    if (staysOpen) {
      this.suggestions.typed('');
    } else {
      this.close();
    }
  }

  protected onFocusLeft(event: FocusEvent): void {
    const goesTo = event.relatedTarget as Node | null;

    if (!this.box().nativeElement.contains(goesTo)) {
      this.close();
    }
  }

  protected onKey(event: KeyboardEvent): void {
    switch (event.key) {
      case 'ArrowDown':
      case 'ArrowUp':
        event.preventDefault();
        this.open();
        this.move(event.key === 'ArrowDown' ? 1 : -1);
        break;

      case 'Enter':
        this.enter();
        break;

      case 'Escape':
        event.preventDefault();
        this.escape();
        break;

      case 'Tab':
        this.close();
        break;
    }
  }

  protected choose(row: SearchRow): void {
    if (row.searchFor !== undefined) {
      this.search.setText(row.searchFor);
      this.submit();
      return;
    }

    row.run?.();
    this.leave();
  }

  private enter(): void {
    const marked = this.choices().find((row) => row.id === this.markedId());

    if (this.isOpen() && marked) {
      this.choose(marked);
    } else {
      this.submit();
    }
  }

  private submit(): void {
    this.search.submit();
    this.close();

    // Puts the on-screen keyboard away, so that the results can be seen.
    if (this.viewport.isPhone()) {
      this.field().nativeElement.blur();
    }
  }

  /** First closes the list, then clears the field, then leaves it. */
  private escape(): void {
    if (this.isOpen()) {
      this.close();
    } else if (this.search.text()) {
      this.search.clear();
    } else {
      this.field().nativeElement.blur();
    }
  }

  /** The arrows go round. */
  private move(step: 1 | -1): void {
    const ids = this.choices().map((row) => row.id);

    if (ids.length === 0) {
      return;
    }

    const index = ids.indexOf(this.markedId() ?? '');
    const from = index >= 0 ? index : step === 1 ? -1 : 0;

    this.markedId.set(ids[(from + step + ids.length) % ids.length]);
  }
}
