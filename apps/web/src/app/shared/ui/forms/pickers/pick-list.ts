import {
  Component,
  DestroyRef,
  ElementRef,
  Injector,
  Signal,
  afterNextRender,
  afterRenderEffect,
  computed,
  inject,
  linkedSignal,
  signal,
  untracked,
  viewChild,
  viewChildren,
} from '@angular/core';

import { Button } from '../../button/button';
import { FilamentDot } from '../../filament/filament-dot';
import { SpoolGlyph } from '../../filament/spool-glyph';
import { Icon } from '../../icon/icon';
import { nextId } from '../fields/next-id';
import { injectSurfaceData } from './form-surfaces';

export interface PickOption<Value> {
  value: Value;
  text: string;
  hint?: string;

  /** Options with the same group stand together under it. */
  group?: string;

  /** Why it can't be chosen. It stays in the list and takes the place of the hint. */
  unavailable?: string;

  /** A filament colour as #RRGGBB, `null` when unknown. */
  dot?: string | null;

  spool?: { colour: string | null; netGrams: number | null; fullGrams?: number };
}

export type PickListStatus = 'ready' | 'loading' | 'failed';

export interface PickListData<Value> {
  label: string;
  options: Signal<readonly PickOption<Value>[]>;
  status: Signal<PickListStatus>;
  selected: Value | null;
  choose: (value: Value) => void;

  /** Tab: closes the list and goes to the next control. */
  leave: () => void;

  /** Where the list opens when nothing is chosen, or the choice isn't one of the options. */
  startAt?: Value;

  /** From 8 options by default. */
  search?: boolean;

  /** "No collection called “garden”" */
  emptyText?: (query: string) => string;

  /** Offers `Create “garden”` when nothing is found. */
  create?: (name: string) => void;

  /** "The spools didn’t load" */
  failedText?: string;
  retry?: () => void;

  /** The field takes over what is typed while its list is open. */
  typeInstead?: (key: string) => void;
}

const SEARCH_FROM_OPTIONS = 8;

const SHOW_LOADING_AFTER_MS = 300;

/** Any part of the name, without regard to capitals and accents. */
export function foldText(text: string): string {
  return text
    .normalize('NFD')
    .replace(/\p{Diacritic}/gu, '')
    .toLowerCase();
}

/** A list to choose one option from (P2.6 to P2.9, P6.3). Content of a `list` surface. */
@Component({
  selector: 'app-pick-list',
  imports: [Button, FilamentDot, Icon, SpoolGlyph],
  templateUrl: './pick-list.html',
  styles: `
    /* The ring is on the option that Enter chooses, not around the whole list. */
    .options:focus-visible {
      outline: none;
    }

    .options:focus-visible .on {
      outline: 2.5px solid var(--focus);
      outline-offset: -2.5px;
    }
  `,
})
export class PickList<Value> {
  protected readonly data = injectSurfaceData<PickListData<Value>>();

  protected readonly listId = nextId('list');

  protected readonly query = signal('');

  protected readonly hasSearch = computed(
    () => this.data.search ?? this.data.options().length >= SEARCH_FROM_OPTIONS,
  );

  protected readonly found = computed(() => {
    const query = foldText(this.query().trim());
    const options = this.data.options();

    return query ? options.filter((option) => foldText(option.text).includes(query)) : options;
  });

  protected readonly canCreate = computed(
    () => !!this.data.create && this.query().trim() !== '' && this.found().length === 0,
  );

  /** The option that Enter chooses. Moving to it is not choosing it. */
  protected readonly active = linkedSignal<readonly PickOption<Value>[], number>({
    source: this.found,
    computation: (options) => {
      if (this.query()) {
        return 0;
      }

      const wanted = [this.data.selected, this.data.startAt];
      const index = wanted
        .map((value) => options.findIndex((option) => option.value === value))
        .find((found) => found >= 0);

      return index ?? 0;
    },
  });

  protected readonly showsLoading = signal(false);

  private readonly searchField = viewChild<ElementRef<HTMLInputElement>>('search');

  private readonly list = viewChild<ElementRef<HTMLElement>>('list');

  private readonly rows = viewChildren<ElementRef<HTMLElement>>('row');

  private readonly injector = inject(Injector);

  constructor() {
    const timer = setTimeout(() => this.showsLoading.set(true), SHOW_LOADING_AFTER_MS);

    inject(DestroyRef).onDestroy(() => clearTimeout(timer));

    // The options can arrive after the list opened; the focus goes to them once.
    const focusing = afterRenderEffect(() => {
      const target = this.searchField() ?? this.list();

      if (!target) {
        return;
      }

      target.nativeElement.focus({ preventScroll: true });
      untracked(() => this.centreActive());
      focusing.destroy();
    });
  }

  protected isGroupStart(index: number): boolean {
    const group = this.found()[index].group;

    return !!group && group !== this.found()[index - 1]?.group;
  }

  protected rowId(index: number): string {
    return `${this.listId}-${index}`;
  }

  protected choose(index: number): void {
    if (this.canCreate()) {
      this.data.create?.(this.query().trim());
      return;
    }

    const option = this.found()[index];

    if (option && !option.unavailable) {
      this.data.choose(option.value);
    }
  }

  protected onKey(event: KeyboardEvent): void {
    if (event.key === 'Tab') {
      this.data.leave();
      return;
    }

    if (event.ctrlKey || event.metaKey || event.altKey) {
      return;
    }

    const isTyping = event.target === this.searchField()?.nativeElement;
    const isChoice = event.key === 'Enter' || (event.key === ' ' && !isTyping);

    if (isChoice) {
      event.preventDefault();
      this.choose(this.active());
      return;
    }

    const target = this.targetOf(event.key, isTyping);

    if (target !== null) {
      event.preventDefault();
      this.moveTo(target);
      return;
    }

    if (!isTyping) {
      this.useTypedKey(event);
    }
  }

  private targetOf(key: string, isTyping: boolean): number | null {
    const count = this.found().length;

    if (count === 0) {
      return null;
    }

    switch (key) {
      case 'ArrowDown':
        return (this.active() + 1) % count;
      case 'ArrowUp':
        return (this.active() + count - 1) % count;
      // In the search field these keys move the cursor.
      case 'Home':
        return isTyping ? null : 0;
      case 'End':
        return isTyping ? null : count - 1;
      default:
        return null;
    }
  }

  private useTypedKey(event: KeyboardEvent): void {
    const isErasing = event.key === 'Backspace' || event.key === 'Delete';

    if (this.data.typeInstead && (event.key.length === 1 || isErasing)) {
      event.preventDefault();
      this.data.typeInstead(isErasing ? '' : event.key);
      return;
    }

    if (event.key.length === 1) {
      this.moveToLetter(event.key);
    }
  }

  private moveToLetter(letter: string): void {
    const options = this.found();
    const order = options.map((_, step) => (this.active() + 1 + step) % options.length);
    const next = order.find((index) => foldText(options[index].text).startsWith(foldText(letter)));

    if (next !== undefined) {
      this.moveTo(next);
    }
  }

  /** Scrolls only the list, not the page behind it. */
  private centreActive(): void {
    const list = this.list()?.nativeElement;
    const row = this.rows()[this.active()]?.nativeElement;

    if (list && row) {
      list.scrollTop = row.offsetTop - (list.clientHeight - row.offsetHeight) / 2;
    }
  }

  private moveTo(index: number): void {
    this.active.set(index);

    afterNextRender(
      () => this.rows()[index]?.nativeElement.scrollIntoView?.({ block: 'nearest' }),
      { injector: this.injector },
    );
  }
}
