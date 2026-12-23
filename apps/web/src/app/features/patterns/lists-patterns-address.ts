/** Board P13.1 to P13.3 with a real address: filter, sort, page and Back can be tried by hand. */
import { Component, ElementRef, computed, viewChild } from '@angular/core';

import { flagFilter, pageFilter, urlFilters } from '../../core/data/url-filters';
import { FilamentDot } from '../../shared/ui/filament/filament-dot';
import { DataTable, TableColumn } from '../../shared/ui/lists/data-table';
import { ListToolbar } from '../../shared/ui/lists/list-toolbar';
import { Pager } from '../../shared/ui/lists/pager';
import { createSelection } from '../../shared/ui/lists/selection';
import { SortState, sortFilter, sortRows } from '../../shared/ui/lists/sorting';
import { RowPicture } from '../../shared/ui/lists/table-slots';
import { ToggleChip } from '../../shared/ui/lists/toggle-chip';
import { PatternCell } from './lists-patterns-cell';
import { MODELS, PrintedModel } from './lists-patterns-data';

const PAGE_SIZE = 24;

const COPIES = 15;

const BLACK = '#2A2D2B';

/** Enough rows for three pages; the copies are numbered so that each name is its own. */
const MANY_MODELS: PrintedModel[] = Array.from({ length: COPIES }, (_, copy) =>
  MODELS.map((model) =>
    copy === 0
      ? model
      : { ...model, id: `${model.id}-${copy + 1}`, name: `${model.name} ${copy + 1}` },
  ),
).flat();

@Component({
  selector: 'app-lists-patterns-address',
  imports: [DataTable, FilamentDot, ListToolbar, Pager, PatternCell, RowPicture, ToggleChip],
  template: `
    <app-pattern-cell
      heading="1 to 3, 7. Table, sorting, selecting"
      explains="Filter, sort and page are in the address, so Back undoes them. Below 900 px the table is a list. “Select” shows the tick boxes."
    >
      <div class="col g12">
        <h3 #title class="t3" tabindex="-1">Models</h3>

        <div>
          <app-toggle-chip
            label="Black only"
            [on]="filters.values().black"
            (onChange)="filters.set({ black: $event })"
          />
        </div>

        <app-list-toolbar label="Selected models" [selection]="selection">
          <button bulkActions type="button" class="btn sm">Add to collection</button>
          <button bulkActions type="button" class="btn sm">Add tag</button>
          <button bulkActions type="button" class="btn sm">Archive</button>
        </app-list-toolbar>

        <app-data-table
          caption="Models"
          [columns]="columns"
          [rows]="pageRows()"
          [rowId]="id"
          [rowName]="name"
          [rowLink]="link"
          [phoneLine]="phoneLine"
          [sort]="filters.values().sort"
          [selection]="selection"
          [total]="found().length"
          (sortChange)="sortBy($event)"
          (selectAllFound)="selectAllFound()"
        >
          <ng-template appRowPicture let-model>
            <span class="tile grid size-full place-items-center rounded-s">
              <app-filament-dot [size]="28" [colour]="model.colour" />
            </span>
          </ng-template>
        </app-data-table>

        <app-pager
          noun="models"
          [page]="filters.values().page"
          [total]="found().length"
          (pageChange)="focusTitle()"
        />
      </div>
    </app-pattern-cell>
  `,
  host: { class: 'block' },
})
export class ListsPatternsAddress {
  protected readonly columns: TableColumn<PrintedModel>[] = [
    { key: 'name', title: 'Model', sort: 'name' },
    {
      key: 'time',
      title: 'Print time',
      sort: 'duration',
      end: true,
      text: (model) => model.time,
    },
    { key: 'printed', title: 'Last printed', sort: 'date', text: (model) => model.printed },
  ];

  protected readonly filters = urlFilters({
    sort: sortFilter(['name', 'time', 'printed'], { key: 'printed', direction: 'desc' }),
    black: flagFilter(),
    page: pageFilter(),
  });

  protected readonly found = computed(() => {
    const { sort, black } = this.filters.values();
    const value = (model: PrintedModel) => {
      if (sort.key === 'time') {
        return model.seconds;
      }

      return sort.key === 'printed' ? model.printedAt : model.name;
    };
    const models = black ? MANY_MODELS.filter((model) => model.colour === BLACK) : MANY_MODELS;

    return sortRows(models, value, (model) => model.name, sort.direction);
  });

  protected readonly pageRows = computed(() => {
    const start = (this.filters.values().page - 1) * PAGE_SIZE;

    return this.found().slice(start, start + PAGE_SIZE);
  });

  protected readonly selection = createSelection();

  private readonly title = viewChild.required<ElementRef<HTMLElement>>('title');

  protected readonly id = (model: PrintedModel) => model.id;

  protected readonly name = (model: PrintedModel) => model.name;

  // Any other page will do, to try that Back finds the same place in the list.
  protected readonly link = () => '/patterns/shell';

  protected readonly phoneLine = (model: PrintedModel) =>
    `${model.time ?? 'Print time unknown'}, printed ${model.printed}`;

  protected sortBy(sort: SortState): void {
    void this.filters.set({ sort });
  }

  protected selectAllFound(): void {
    this.selection.selectAll(this.found().map((model) => model.id));
  }

  protected focusTitle(): void {
    this.title().nativeElement.focus({ preventScroll: true });
  }
}
