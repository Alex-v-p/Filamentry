/** Board P13: lists, sorting, selecting, pages, long names, the phone list. */
import { Component, computed, signal } from '@angular/core';

import { Note } from '../../shared/ui/feedback/note';
import { FilamentDot } from '../../shared/ui/filament/filament-dot';
import { DataTable, TableColumn } from '../../shared/ui/lists/data-table';
import { ListToolbar } from '../../shared/ui/lists/list-toolbar';
import { Pager } from '../../shared/ui/lists/pager';
import { PhoneListTools } from '../../shared/ui/lists/phone-list-tools';
import { SelectionBar } from '../../shared/ui/lists/selection-bar';
import { createSelection } from '../../shared/ui/lists/selection';
import { ShowMore } from '../../shared/ui/lists/show-more';
import { SortState, sortRows } from '../../shared/ui/lists/sorting';
import { RowPicture } from '../../shared/ui/lists/table-slots';
import { TagList } from '../../shared/ui/lists/tag-list';
import { PatternCell } from './lists-patterns-cell';
import { MODELS, PrintedModel } from './lists-patterns-data';

@Component({
  selector: 'app-lists-patterns-lists',
  imports: [
    DataTable,
    FilamentDot,
    ListToolbar,
    Note,
    Pager,
    PatternCell,
    PhoneListTools,
    RowPicture,
    SelectionBar,
    ShowMore,
    TagList,
  ],
  templateUrl: './lists-patterns-lists.html',
  host: { class: 'col g32' },
})
export class ListsPatternsLists {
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

  protected readonly sort = signal<SortState>({ key: 'printed', direction: 'desc' });

  protected readonly rows = computed(() => {
    const { key, direction } = this.sort();
    const value = (model: PrintedModel) => {
      if (key === 'time') {
        return model.seconds;
      }

      return key === 'printed' ? model.printedAt : model.name;
    };

    return sortRows(MODELS, value, (model) => model.name, direction);
  });

  protected readonly selection = createSelection();

  protected readonly phoneSelection = createSelection();

  protected readonly emptySelection = createSelection();

  protected readonly id = (model: PrintedModel) => model.id;

  protected readonly name = (model: PrintedModel) => model.name;

  protected readonly phoneLine = (model: PrintedModel) =>
    `${model.time ?? 'Print time unknown'}, printed ${model.printed}`;

  protected readonly manyTags = [
    'kabels',
    'muurdoorvoer',
    'Kabeldoorvoerbeschermingshuls voor netwerkkabels',
    ...Array.from({ length: 9 }, (_, i) => `tag ${i + 4}`),
  ];

  constructor() {
    this.emptySelection.start();
    this.phoneSelection.start();
    this.phoneSelection.toggle('comb', ['comb']);
  }

  protected selectAllFound(): void {
    this.selection.selectAll(MODELS.map((model) => model.id));
  }
}
