import { _IdGenerator } from '@angular/cdk/a11y';
import {
  Component,
  ElementRef,
  Injector,
  Signal,
  afterNextRender,
  booleanAttribute,
  computed,
  effect,
  inject,
  input,
  linkedSignal,
  output,
  signal,
  untracked,
} from '@angular/core';

import { ResourceStatus } from '../../../core/data/resource';
import { createLoadPhase } from '../feedback/load-phase';
import { Icon } from '../icon/icon';
import { nextIndex, plainText } from './list-keys';
import { PickListClosing, PickListCreate, PickListState, PickOption } from './pick-list-types';
import { PickPictureView } from './pick-picture';

const SEARCH_FROM_OPTIONS = 8;

interface Row<Value> {
  option: PickOption<Value> | null;
  /** The text to create; only on the last row, instead of an option. */
  create: string | null;
  /** The group title above this row. */
  heading: string | null;
}

/**
 * A list to choose from (P2.6 to P2.9), for inside a surface. `openPickList` shows one below its
 * field. With `multiple` every row has a tick box and the list stays open; the surface around it
 * then has a button that applies the choice.
 */
@Component({
  selector: 'app-pick-list',
  imports: [Icon, PickPictureView],
  templateUrl: './pick-list.html',
  host: { class: 'flex min-h-0 flex-col' },
})
export class PickList<Value> {
  readonly title = input.required<string>();

  readonly state = input.required<PickListState<Value>>();

  readonly chosen = input<readonly Value[]>([]);

  readonly multiple = input(false, { transform: booleanAttribute });

  /**
   * There is a search from 8 options on. `true` shows it for fewer too, to compare; `false` never
   * shows it, for a list in a fixed order such as the times of a day.
   */
  readonly searchable = input(undefined, { transform: optionalBoolean });

  /** Where the list opens when nothing is chosen, or the choice isn't one of the options. */
  readonly startAt = input<Value | undefined>(undefined);

  /** The field it belongs to takes over what is typed: a character, or empty after erasing. */
  readonly typeInstead = input<((typed: string) => void) | undefined>(undefined);

  readonly create = input<PickListCreate | null>(null);

  /** A row under the list, such as why something isn't offered. */
  readonly closing = input<PickListClosing | null>(null);

  /** For values that are objects. */
  readonly sameValue = input<(a: Value, b: Value) => boolean>(Object.is);

  /** The option that was chosen, or with `multiple` ticked or unticked. */
  readonly picked = output<Value>();

  readonly created = output<string>();

  readonly retried = output<void>();

  readonly closingChosen = output<void>();

  protected readonly id = inject(_IdGenerator).getId('pick-list-');

  protected readonly typed = signal('');

  protected readonly showsSkeleton = computed(() => this.loadPhase.view() === 'skeleton');

  protected readonly isSlow = computed(() => this.loadPhase.slow());

  /** What is in view. That runs behind an answer that comes just after the skeleton. */
  protected readonly view = computed<PickListState<Value>>(() => {
    const state = this.state();
    const lastFailure = this.lastFailure();

    if (state.status !== 'loading') {
      return this.showsSkeleton() ? { status: 'loading' } : state;
    }

    return this.loadPhase.view() === 'failed'
      ? { status: 'failed', text: state.overdue ?? lastFailure ?? `${this.title()} didn’t load` }
      : state;
  });

  /** Stays in view for the first moment after "Try again". */
  private readonly lastFailure = linkedSignal<PickListState<Value>, string | null>({
    source: () => this.state(),
    computation: (state, previous) =>
      state.status === 'failed' ? state.text : (previous?.value ?? null),
  });

  protected readonly hasSearch = computed(
    () =>
      this.view().status === 'ready' &&
      (this.searchable() ?? this.options().length >= SEARCH_FROM_OPTIONS),
  );

  protected readonly rows = computed<readonly Row<Value>[]>(() => {
    const typed = plainText(this.typed());
    const found = this.options().filter((option) => plainText(option.text).includes(typed));

    const rows = found.map<Row<Value>>((option, index) => ({
      option,
      create: null,
      heading: option.group && option.group !== found[index - 1]?.group ? option.group : null,
    }));

    const isNew = !!typed && !this.options().some((option) => plainText(option.text) === typed);

    if (this.create() && isNew && !rows.length) {
      rows.push({ option: null, create: this.typed().trim(), heading: null });
    }

    return rows;
  });

  protected readonly failure = computed(() => {
    const state = this.view();

    return state.status === 'failed' ? state.text : '';
  });

  protected readonly nothingFound = computed(() => {
    const typed = this.typed().trim();
    const hasFound = this.rows().some((row) => row.option);

    if (this.view().status !== 'ready' || hasFound || !typed) {
      return null;
    }

    return this.create()?.nothingFound(typed) ?? `Nothing called “${typed}”`;
  });

  /** The row the keys work on: the current value first, and the first row after typing. */
  protected readonly active = linkedSignal(() => {
    const hasTyped = !!this.typed();
    const hasOptions = this.options().length > 0;

    if (hasTyped || !hasOptions) {
      return 0;
    }

    return untracked(() => this.openingRow());
  });

  private readonly options = computed(() => {
    const state = this.view();

    return state.status === 'ready' ? state.options : [];
  });

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly injector = inject(Injector);

  private readonly loadSource: { status: Signal<ResourceStatus>; problem: Signal<unknown> } = {
    status: computed(() => this.state().status),
    // Every failure is a new object.
    problem: this.state,
  };

  private readonly loadPhase = createLoadPhase(() => this.loadSource);

  constructor() {
    const status = computed(() => this.view().status);

    effect(() => {
      if (status() !== 'loading') {
        untracked(() => this.focusWhenWaiting());
      }

      if (status() === 'ready') {
        afterNextRender(() => this.centreActive(), { injector: this.injector });
      }
    });
  }

  /** The row that Enter chooses. With tick boxes and no search the row itself has the focus. */
  protected isMarked(index: number): boolean {
    return index === this.active() && (this.hasSearch() || !this.multiple());
  }

  protected isChosen(row: Row<Value>): boolean {
    const { option } = row;

    return !!option && this.chosen().some((value) => this.sameValue()(value, option.value));
  }

  protected choose(row: Row<Value>, index: number): void {
    this.active.set(index);

    if (row.create !== null) {
      this.created.emit(row.create);
    } else if (row.option && !row.option.unavailable) {
      this.picked.emit(row.option.value);
    }
  }

  protected type(event: Event): void {
    this.typed.set((event.target as HTMLInputElement).value);
  }

  protected handleKey(event: KeyboardEvent): void {
    const rows = this.rows();
    const isTyping = event.target instanceof HTMLInputElement;
    const isLetter = [...event.key].length === 1;

    if (isTyping && (isLetter || event.isComposing)) {
      return;
    }

    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();

      const row = rows[this.active()];

      if (row) {
        this.choose(row, this.active());
      }

      return;
    }

    const typeInstead = this.typeInstead();
    const isErasing = event.key === 'Backspace' || event.key === 'Delete';
    const isShortcut = event.ctrlKey || event.metaKey || event.altKey;

    if (typeInstead && !isTyping && !isShortcut && (isLetter || isErasing)) {
      event.preventDefault();
      typeInstead(isErasing ? '' : event.key);
      return;
    }

    this.move(event);
  }

  /**
   * On the button of the closing row, which comes after the last option. Enter and Space stay the
   * button's own.
   */
  protected handleClosingKey(event: KeyboardEvent): void {
    const last = this.rows().length - 1;
    const target = { ArrowUp: last, End: last, ArrowDown: 0, Home: 0 }[event.key];

    if (target === undefined || hasModifier(event)) {
      return;
    }

    event.preventDefault();

    if (last >= 0) {
      this.goTo(target);
    } else if (event.key === 'ArrowUp' || event.key === 'Home') {
      // Nothing matches: the way back to the search, to change it.
      this.focusSearch();
    }
  }

  private move(event: KeyboardEvent): void {
    const rows = this.rows();
    const isAtEnd = this.active() >= rows.length - 1;

    // Only this key goes past the options, so that End stays with the last of them.
    if (this.closing() && event.key === 'ArrowDown' && isAtEnd && !hasModifier(event)) {
      event.preventDefault();
      this.active.set(rows.length);
      this.element.querySelector<HTMLElement>('[data-closing-action]')?.focus();
      return;
    }

    const labels = rows.map((row) => row.option?.text ?? '');
    const next = nextIndex(event, this.active(), labels);

    if (next !== null) {
      event.preventDefault();
      this.goTo(next);
    }
  }

  private goTo(index: number): void {
    this.active.set(index);
    this.focusSearch();
    this.showActive(!this.hasSearch());
  }

  private focusSearch(): void {
    this.element.querySelector<HTMLElement>('[role="combobox"]')?.focus();
  }

  protected keepSearchFocused(event: MouseEvent): void {
    if (this.hasSearch()) {
      event.preventDefault();
    }
  }

  protected retry(): void {
    this.waitOnSurface();
    // The list may still count as loading, when the first try had no answer.
    this.loadPhase.restart();
    this.retried.emit();
  }

  /** The current value, else where the caller wants to start, else the first row. */
  private openingRow(): number {
    const rows = this.rows();
    const startAt = this.startAt();
    const chosen = rows.findIndex((row) => this.isChosen(row));

    if (chosen >= 0 || startAt === undefined) {
      return Math.max(0, chosen);
    }

    return Math.max(
      0,
      rows.findIndex((row) => row.option && this.sameValue()(startAt, row.option.value)),
    );
  }

  private activeRow(): HTMLElement | null {
    return this.element.querySelector<HTMLElement>(`#${this.id}-${this.active()}`);
  }

  /** Shows what comes before and after it too. Scrolls only the list, not the page behind it. */
  private centreActive(): void {
    const row = this.activeRow();
    const list = row?.parentElement;

    if (row && list) {
      const rowTop = row.getBoundingClientRect().top - list.getBoundingClientRect().top;

      list.scrollTop += rowTop - (list.clientHeight - row.offsetHeight) / 2;
    }
  }

  private showActive(takesFocus: boolean): void {
    afterNextRender(
      () => {
        const row = this.activeRow();

        row?.scrollIntoView?.({ block: 'nearest' });

        if (takesFocus) {
          row?.focus();
        }
      },
      { injector: this.injector },
    );
  }

  /** The focus waits on the surface until there is something to focus. */
  private waitOnSurface(): void {
    this.element.closest<HTMLElement>('[tabindex="-1"]')?.focus();
  }

  private focusWhenWaiting(): void {
    const document = this.element.ownerDocument;

    if (this.element.contains(document.activeElement)) {
      // On "Try again", which is about to disappear.
      this.waitOnSurface();
    }

    afterNextRender(
      () => {
        const focused = document.activeElement;
        const isWaiting = !!focused && focused !== document.body && focused.contains(this.element);

        if (isWaiting) {
          this.element.querySelector<HTMLElement>('[data-surface-focus]')?.focus();
        }
      },
      { injector: this.injector },
    );
  }
}

function hasModifier({ ctrlKey, altKey, metaKey }: KeyboardEvent): boolean {
  return ctrlKey || altKey || metaKey;
}

function optionalBoolean(value: unknown): boolean | undefined {
  return value === undefined ? undefined : booleanAttribute(value);
}
