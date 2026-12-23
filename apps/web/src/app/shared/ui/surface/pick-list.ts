import { _IdGenerator } from '@angular/cdk/a11y';
import {
  Component,
  DestroyRef,
  ElementRef,
  Injector,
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

import { Icon } from '../icon/icon';
import { nextIndex, plainText } from './list-keys';
import { LoadingTime } from './loading-time';
import { PickListCreate, PickListState, PickOption } from './pick-list-types';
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

  /** From 8 options there is always a search; `true` shows it for fewer, to compare. */
  readonly searchable = input(false, { transform: booleanAttribute });

  readonly create = input<PickListCreate | null>(null);

  /** For values that are objects. */
  readonly sameValue = input<(a: Value, b: Value) => boolean>(Object.is);

  /** The option that was chosen, or with `multiple` ticked or unticked. */
  readonly picked = output<Value>();

  readonly created = output<string>();

  readonly retried = output<void>();

  protected readonly id = inject(_IdGenerator).getId('pick-list-');

  protected readonly typed = signal('');

  protected readonly showsSkeleton = computed(() =>
    ['skeleton', 'slow'].includes(this.loadingTime.phase()),
  );

  protected readonly isSlow = computed(() => this.loadingTime.phase() === 'slow');

  /** What is in view. That runs behind an answer that comes just after the skeleton. */
  protected readonly view = computed<PickListState<Value>>(() => {
    const state = this.state();
    const phase = this.loadingTime.phase();

    if (phase === 'overdue' && state.status === 'loading') {
      return { status: 'failed', text: state.overdue ?? `${this.title()} didn’t load` };
    }

    return phase === 'done' || phase === 'overdue' ? state : { status: 'loading' };
  });

  protected readonly hasSearch = computed(
    () =>
      this.view().status === 'ready' &&
      (this.searchable() || this.options().length >= SEARCH_FROM_OPTIONS),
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

    return this.create()?.nothingFound(typed) ?? `Nothing found for “${typed}”`;
  });

  /** The row the keys work on: the current value first, and the first row after typing. */
  protected readonly active = linkedSignal(() => {
    const hasTyped = !!this.typed();
    const hasOptions = this.options().length > 0;

    if (hasTyped || !hasOptions) {
      return 0;
    }

    return untracked(() =>
      Math.max(
        0,
        this.rows().findIndex((row) => this.isChosen(row)),
      ),
    );
  });

  private readonly options = computed(() => {
    const state = this.view();

    return state.status === 'ready' ? state.options : [];
  });

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly injector = inject(Injector);

  private readonly loadingTime = new LoadingTime();

  constructor() {
    const isLoading = computed(() => this.state().status === 'loading');
    const status = computed(() => this.view().status);

    effect(() => {
      if (isLoading()) {
        untracked(() => this.loadingTime.start());
      } else {
        untracked(() => this.loadingTime.finish());
      }
    });

    effect(() => {
      if (status() !== 'loading') {
        untracked(() => this.focusWhenWaiting());
      }
    });

    inject(DestroyRef).onDestroy(() => this.loadingTime.stop());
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

    const labels = rows.map((row) => row.option?.text ?? '');
    const next = nextIndex(event, this.active(), labels);

    if (next === null) {
      return;
    }

    event.preventDefault();
    this.active.set(next);
    this.showActive(!isTyping);
  }

  protected keepSearchFocused(event: MouseEvent): void {
    if (this.hasSearch()) {
      event.preventDefault();
    }
  }

  protected retry(): void {
    this.waitOnSurface();
    // The list may still count as loading, when the first try had no answer.
    this.loadingTime.start();
    this.retried.emit();
  }

  private showActive(takesFocus: boolean): void {
    afterNextRender(
      () => {
        const row = this.element.querySelector<HTMLElement>(`#${this.id}-${this.active()}`);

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
