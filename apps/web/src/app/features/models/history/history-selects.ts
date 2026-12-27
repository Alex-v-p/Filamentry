/** The filters for revision, filament and year: above the list, and in a sheet on a phone (M36.26). */
import { Component, computed, input, output, signal } from '@angular/core';

import { Button } from '../../../shared/ui/button/button';
import { SelectField } from '../../../shared/ui/forms';
import {
  PickOption,
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { printsText } from '../data/model-words';
import type { HistoryFilters } from './history-values';

/** Without the result, which has buttons of its own. */
export type SelectedFilters = Pick<HistoryFilters, 'revision' | 'filament' | 'year'>;

export interface FilterOptions {
  revision: readonly PickOption<string>[];

  filament: readonly PickOption<string>[];

  year: readonly PickOption<string>[];
}

export const NOTHING_SELECTED: SelectedFilters = { revision: null, filament: null, year: null };

@Component({
  selector: 'app-history-selects',
  imports: [SelectField],
  host: { class: 'contents' },
  template: `
    @for (field of fields; track field.key) {
      <app-select-field
        [label]="field.label"
        [failedText]="field.failedText"
        [options]="options()[field.key]"
        [value]="selected()[field.key] ?? ''"
        (valueChange)="choose(field.key, $event)"
      />
    }
  `,
})
export class HistorySelects {
  readonly options = input.required<FilterOptions>();

  readonly selected = input.required<SelectedFilters>();

  readonly selectedChange = output<SelectedFilters>();

  protected readonly fields = [
    { key: 'revision', label: 'Revision', failedText: 'The revisions didn’t load' },
    { key: 'filament', label: 'Filament', failedText: 'The filaments didn’t load' },
    { key: 'year', label: 'Year', failedText: 'The years didn’t load' },
  ] as const;

  protected choose(key: keyof SelectedFilters, value: string | null): void {
    this.selectedChange.emit({ ...this.selected(), [key]: value || null });
  }
}

interface SheetData {
  options: FilterOptions;

  selected: SelectedFilters;

  /** How many prints these filters leave. */
  countWith: (selected: SelectedFilters) => number;
}

@Component({
  selector: 'app-history-filter-sheet',
  imports: [Button, HistorySelects, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <div class="col g16">
        <app-history-selects [options]="data.options" [(selected)]="selected" />
      </div>

      <button surfaceOther appButton (click)="surface.close(nothing)">Clear</button>

      <button surfaceMain appButton kind="primary" (click)="surface.close(selected())">
        Show {{ count() }}
      </button>
    </app-surface-frame>
  `,
})
class HistoryFilterSheet {
  protected readonly surface = injectSurface<SheetData, SelectedFilters>();

  protected readonly data = this.surface.data;

  protected readonly nothing = NOTHING_SELECTED;

  protected readonly selected = signal(this.data.selected);

  protected readonly count = computed(() => printsText(this.data.countWith(this.selected())));
}

/** `undefined` when it was closed without a choice. */
export function askHistoryFilters(
  surfaces: Surfaces,
  data: SheetData,
  origin: HTMLElement,
): Promise<SelectedFilters | undefined> {
  return surfaces.open<HistoryFilterSheet, SheetData, SelectedFilters>(HistoryFilterSheet, {
    // A popover is a sheet on a phone.
    kind: 'popover',
    title: 'Filters',
    origin,
    data,
  }).closed;
}
