import { _IdGenerator } from '@angular/cdk/a11y';
import { DOCUMENT } from '@angular/common';
import {
  Component,
  DestroyRef,
  ElementRef,
  afterNextRender,
  afterRenderEffect,
  computed,
  effect,
  inject,
  input,
  linkedSignal,
  signal,
  untracked,
  viewChild,
} from '@angular/core';

import { Icon } from '../../shared/ui/icon/icon';
import { SurfaceHistory } from '../../shared/ui/surface/surface-history';
import { AiState } from '../ai/ai-state';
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

  private readonly answers = inject(AiState).answers;

  protected readonly placeholder = computed(() => {
    if (!this.answers()) {
      return 'Search your models';
    }

    return this.short() || this.viewport.isPhone()
      ? 'Search or ask'
      : 'Search or ask about your models';
  });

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

    this.closeByBack();
    this.keepMarkedInView();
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

  /**
   * The cross keeps the focus. The open search of a phone stays where it is; otherwise the list of
   * all models shows.
   */
  protected clear(): void {
    const field = this.field().nativeElement;

    // Read before the focus, which opens the list and so the full-screen search of a phone.
    const staysOpen = this.isFullScreen();

    if (staysOpen) {
      field.focus();
      this.search.clear();
      this.suggestions.typed('');
      return;
    }

    // A closed phone field stays closed: focusing it would cover the list with the search.
    if (this.viewport.isPhone()) {
      void this.search.showAllModels();
      return;
    }

    field.focus();

    void this.search.showAllModels().then(() => {
      // A new page puts the focus on its title, in a timer of its own that runs first.
      setTimeout(() => {
        field.focus();
        this.close();
      });
    });
    this.close();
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

    // The words were only the way to the row; the list it leads to isn't searched for them.
    if (row.leadsToList) {
      this.search.setText('');
    }

    row.run?.();
    this.leave();
  }

  /** On a phone the open search covers the page, so Back closes it (docs/design/flows/D1.md). */
  private closeByBack(): void {
    const history = inject(SurfaceHistory);

    effect((onCleanup) => {
      if (this.isFullScreen()) {
        onCleanup(untracked(() => history.hold(() => this.leave())));
      }
    });
  }

  /** The focus stays in the input, so the browser doesn't scroll to the marked row by itself. */
  private keepMarkedInView(): void {
    const document = inject(DOCUMENT);

    afterRenderEffect(() => {
      const optionId = this.activeDescendant();

      if (optionId) {
        document.getElementById(optionId)?.scrollIntoView?.({ block: 'nearest' });
      }
    });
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
