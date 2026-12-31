import { NgTemplateOutlet } from '@angular/common';
import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  contentChild,
  contentChildren,
  effect,
  inject,
  input,
  linkedSignal,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../icon/icon';
import { PhoneForm } from '../surface';
import { Selection } from './selection';
import { SortKind, SortState, nextSort, sortAnnouncement } from './sorting';
import { RowPicture, TableCell } from './table-slots';

export interface TableColumn<Row> {
  key: string;
  title: string;
  /** Sets the first click and the spoken order; without it the column can't be sorted. */
  sort?: SortKind;
  /** Right-aligned, for amounts. */
  end?: boolean;
  /** `null` is written as "Unknown". Not used when there is an `appCell` for the column. */
  text?: (row: Row) => string | null;
}

export interface RowAction<Row> {
  row: Row;
  /** The "…" button, where the menu opens and the focus returns. */
  origin: HTMLElement;
}

/**
 * A table that is a list below 900 px: name, one line with two values in words, and "…". The first
 * column is the name. In the table only the name is the link, so that the rest of a row can be
 * selected; in the list the whole row opens it, or ticks it while selecting.
 */
@Component({
  selector: 'app-data-table',
  imports: [Icon, NgTemplateOutlet, RouterLink],
  templateUrl: './data-table.html',
  host: { class: 'block' },
})
export class DataTable<Row> {
  /** Names the list for screen readers. */
  readonly caption = input.required<string>();

  readonly columns = input.required<readonly TableColumn<Row>[]>();

  readonly rows = input.required<readonly Row[]>();

  readonly rowId = input.required<(row: Row) => string>();

  readonly rowName = input.required<(row: Row) => string>();

  /** A `routerLink`; without it the name is plain text. */
  readonly rowLink = input<(row: Row) => string | unknown[]>();

  /** The line under the name on a phone: `"2 h 10 min, printed Sat 10 Jan"`. */
  readonly phoneLine = input.required<(row: Row) => string>();

  readonly sort = input<SortState | null>(null);

  readonly selection = input<Selection>();

  /** Everything found, over all pages; offers "Select all 212" once the page is selected. */
  readonly total = input<number>();

  readonly hasActions = input(true);

  readonly form = input<'auto' | 'table' | 'list'>('auto');

  readonly sortChange = output<SortState>();

  readonly more = output<RowAction<Row>>();

  readonly selectAllFound = output<void>();

  protected readonly picture = contentChild(RowPicture);

  private readonly cells = contentChildren(TableCell);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef);

  private readonly isNarrow = inject(PhoneForm).isPhone;

  private readonly injector = inject(Injector);

  private readonly selectAllControl = viewChild<ElementRef<HTMLElement>>('selectAll');

  private readonly scroller = viewChild<ElementRef<HTMLElement>>('scroller');

  /** The table is wider than its panel, so the panel has to be reachable with the keyboard. */
  protected readonly isScrolling = signal(false);

  protected readonly isList = computed(() =>
    this.form() === 'auto' ? this.isNarrow() : this.form() === 'list',
  );

  protected readonly isSelecting = computed(() => this.selection()?.selecting() === true);

  protected readonly pageIds = computed(() => this.rows().map((row) => this.rowId()(row)));

  protected readonly selectedOnPage = computed(() => {
    const selected = this.selection()?.ids();

    return this.pageIds().filter((id) => selected?.has(id)).length;
  });

  protected readonly isPageSelected = computed(
    () => this.rows().length > 0 && this.selectedOnPage() === this.rows().length,
  );

  protected readonly offersAllFound = computed(() => {
    const total = this.total() ?? 0;

    return this.isPageSelected() && total > (this.selection()?.count() ?? 0);
  });

  protected readonly cellTemplates = computed(
    () => new Map(this.cells().map((cell) => [cell.column(), cell.template])),
  );

  // Read out after a change of order, not when the list first shows.
  protected readonly announcement = linkedSignal<SortState | null, string>({
    source: () => this.sort(),
    computation: (sort, previous) => {
      const before = previous?.source;
      const column = this.columns().find((candidate) => candidate.key === sort?.key);
      const isSame = before?.key === sort?.key && before?.direction === sort?.direction;

      if (!previous || isSame || !sort || !column?.sort) {
        return previous?.value ?? '';
      }

      return sortAnnouncement(column.title, column.sort, sort.direction);
    },
  });

  constructor() {
    effect((onCleanup) => {
      const scroller = this.scroller()?.nativeElement;

      this.isScrolling.set(false);

      // Without layout, as in unit tests, nothing is ever too wide.
      if (!scroller || typeof ResizeObserver === 'undefined') {
        return;
      }

      const observer = new ResizeObserver(() =>
        this.isScrolling.set(scroller.scrollWidth > scroller.clientWidth),
      );

      observer.observe(scroller);
      observer.observe(scroller.firstElementChild!);
      onCleanup(() => observer.disconnect());
    });
  }

  /** After "Show 24 more" or an archived row: focus goes to that row's name. */
  focusRow(index: number): void {
    const names = this.element.nativeElement.querySelectorAll<HTMLElement>('[data-row-name]');

    names[index]?.focus();
  }

  protected isSelected(row: Row): boolean {
    return this.selection()?.ids().has(this.rowId()(row)) === true;
  }

  protected toggle(row: Row, event: MouseEvent): void {
    this.selection()?.toggle(this.rowId()(row), this.pageIds(), event.shiftKey);
  }

  protected tapRow(row: Row, event: MouseEvent): void {
    // The tick box and "…" do their own work.
    const isOwnControl = (event.target as Element).closest('label, button') !== null;

    if (this.isSelecting() && !isOwnControl) {
      this.toggle(row, event);
    }
  }

  protected togglePage(): void {
    this.selection()?.setPage(this.pageIds(), !this.isPageSelected());
  }

  protected takeAllFound(): void {
    this.selectAllFound.emit();

    // The offer goes away once everything is selected.
    afterNextRender(() => this.selectAllControl()?.nativeElement.focus(), {
      injector: this.injector,
    });
  }

  protected sortBy(column: TableColumn<Row>): void {
    this.sortChange.emit(nextSort(this.sort(), column.key, column.sort!));
  }
}
