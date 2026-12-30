/** The choices of one filter, the same in its popover, in the panel and in the phone sheet. */
import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  input,
  linkedSignal,
  signal,
} from '@angular/core';

import { FilamentDot } from '../../../shared/ui/filament';
import { SubmitFieldDirective } from '../../../shared/ui/forms';
import { SWATCHES } from '../../../shared/ui/forms/values/colour';
import { SampleMark } from '../../../shared/ui/numbers';
import { plainText } from '../../../shared/ui/surface';
import { LibraryStore } from '../data/library-store';
import {
  Choice,
  FilterDefinition,
  ListDefinition,
  SingleDefinition,
  choiceWords,
} from './filter-catalogue';
import { NOT_COUNTED } from './device-choices';
import type { FilterDraft } from './filter-draft';
import type { FilterCounts } from './filter-choices';
import { SIZE_WORDS } from './filter-words';

/** From this many choices on there is a search field, and only the first ones show. */
const SEARCH_FROM = 8;

const SHOWN_AT_FIRST = 7;

/** The colour of the dot before a colour's name; a name without a swatch has the dashed ring. */
const HEX_BY_NAME: Readonly<Record<string, string>> = Object.fromEntries(
  SWATCHES.map((swatch) => [swatch.name, swatch.hex]),
);

export interface Row {
  value: string;

  words: string;

  automaticOrigin?: Choice['automatic_origin'];

  /** Undefined while the number is on its way, null when it didn't come. */
  count: number | null | undefined;

  ticked: boolean;

  /** A choice that gives nothing can't be ticked, unless it is on already. */
  blocked: boolean;
}

@Component({
  selector: 'app-filter-group',
  imports: [FilamentDot, SampleMark, SubmitFieldDirective],
  templateUrl: './filter-group.html',
  host: { class: 'block' },
})
export class FilterGroup {
  readonly definition = input.required<FilterDefinition>();

  readonly draft = input.required<FilterDraft>();

  readonly counts = input.required<FilterCounts>();

  readonly reveal = input(() => {});

  private readonly store = inject(LibraryStore);

  private readonly injector = inject(Injector);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  protected readonly swatches = HEX_BY_NAME;

  protected readonly search = signal('');

  protected readonly showsAll = signal(false);

  protected readonly sizes = Object.entries(SIZE_WORDS).map(([value, words]) => ({
    value: value as 's' | 'm' | 'l' | 'unknown',
    words,
  }));

  private readonly allRows = computed<Row[]>(() => {
    const definition = this.definition();

    if (definition.kind !== 'list') {
      return [];
    }

    const picked: readonly string[] = this.draft().filters()[definition.id];
    const answer = this.counts().answer();
    const listed = answer ? definition.choices(answer) : [];
    const values = new Set([
      ...(listed.length ? [] : Object.keys(definition.words ?? {})),
      ...listed.map((choice) => choice.value),
      ...picked,
    ]);

    return [...values].map((value) => this.listRow(definition, value, listed));
  });

  protected readonly hasSearch = computed(() => this.allRows().length >= SEARCH_FROM);

  /** Every value that was ticked while this was open, so that unticking doesn't hide its row. */
  private readonly everTicked = linkedSignal<readonly string[], ReadonlySet<string>>({
    source: () =>
      this.allRows()
        .filter((row) => row.ticked)
        .map((row) => row.value),
    computation: (ticked, previous) => new Set([...(previous?.value ?? []), ...ticked]),
  });

  protected readonly rows = computed(() => {
    const wanted = plainText(this.search());
    const rows = this.allRows();

    if (wanted) {
      return rows.filter((row) => plainText(row.words).includes(wanted));
    }

    if (!this.hasSearch() || this.showsAll()) {
      return rows;
    }

    const kept = this.everTicked();

    return rows.filter((row, place) => place < SHOWN_AT_FIRST || kept.has(row.value));
  });

  protected readonly hidden = computed(() =>
    !this.search() && this.rows().length < this.allRows().length ? this.allRows().length : 0,
  );

  protected readonly singles = computed<Row[]>(() => {
    const definition = this.definition();

    return definition.kind === 'single' ? this.singleRows(definition) : [];
  });

  /** The button goes away, so the focus moves to the first tick box it brought. */
  protected showAll(): void {
    const shown = new Set(this.rows().map((row) => row.value));
    const firstNew = this.allRows().findIndex((row) => !shown.has(row.value) && !row.blocked);

    this.showsAll.set(true);

    afterNextRender(
      () =>
        this.element
          .querySelectorAll<HTMLInputElement>('input[type="checkbox"]')
          [firstNew]?.focus(),
      { injector: this.injector },
    );
  }

  protected sizeCount(value: string): number | null | undefined {
    return this.countOf(this.counts().current()?.library.sizes, value);
  }

  protected isSizeBlocked(value: 's' | 'm' | 'l' | 'unknown'): boolean {
    return this.sizeCount(value) === 0 && !this.draft().filters().size.includes(value);
  }

  protected pickSingle(definition: SingleDefinition, value: string): void {
    this.draft().change({ [definition.id]: value });
  }

  private countOf(
    choices: readonly Choice[] | undefined,
    value: string,
  ): number | null | undefined {
    if (choices) {
      const count = choices.find((choice) => choice.value === value)?.count ?? 0;

      return count === NOT_COUNTED ? null : count;
    }

    return this.counts().failed() ? null : undefined;
  }

  private listRow(definition: ListDefinition, value: string, listed: readonly Choice[]): Row {
    const current = this.counts().current();
    const count = this.countOf(current ? definition.choices(current) : undefined, value);
    const ticked = this.draft().isTicked(definition.id, value);
    const known =
      definition.id === 'collection'
        ? this.store.contents()?.collections.find((one) => one.id === value)?.name
        : undefined;
    const choice = listed.find((choice) => choice.value === value);

    return {
      value,
      words: choiceWords(definition, value, choice?.label ?? known),
      automaticOrigin: choice?.automatic_origin,
      count,
      ticked,
      blocked: count === 0 && !ticked,
    };
  }

  private singleRows(definition: SingleDefinition): Row[] {
    const picked = this.draft().filters()[definition.id];
    const current = this.counts().current();
    const counted = current ? definition.choices(current) : undefined;
    // Some models are in none of the choices, such as one printed at an unknown time, so only the
    // server's total is right. With a choice picked that total is of the choice.
    const notCounted = this.counts().failed() ? null : undefined;
    const total = current ? current.total : notCounted;
    const any = {
      value: '',
      words: definition.anyWords,
      count: picked ? null : total,
      ticked: !picked,
      blocked: false,
    };

    return [
      any,
      ...Object.entries(definition.words).map(([value, words]) => {
        const count = this.countOf(counted, value);
        const ticked = picked === value;

        return { value, words, count, ticked, blocked: count === 0 && !ticked };
      }),
    ];
  }
}
