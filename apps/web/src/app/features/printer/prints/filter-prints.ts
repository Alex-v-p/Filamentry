/** "Filter prints" (J18.3): result, when, and three yes or no. */
import { Component, signal } from '@angular/core';

import { CheckboxField } from '../../../shared/ui/forms/fields/checkbox-field';
import { DateField } from '../../../shared/ui/forms/fields/date-field';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';

export interface PrintFilterChoice {
  result: string[];

  from: string;

  to: string;

  needs: boolean;

  unlinked: boolean;

  hand: boolean;
}

export const NO_FILTERS: PrintFilterChoice = {
  result: [],
  from: '',
  to: '',
  needs: false,
  unlinked: false,
  hand: false,
};

interface FilterData {
  choice: PrintFilterChoice;

  results: { value: string; label: string; count: number }[];

  counts: { needs: number; unlinked: number; hand: number };
}

@Component({
  selector: 'app-filter-prints',
  imports: [CheckboxField, DateField, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <fieldset class="col g4">
        <legend class="b">Result</legend>

        @for (one of data.results; track one.value) {
          <app-checkbox-field
            [label]="one.label + ' ' + one.count"
            [checked]="draft().result.includes(one.value)"
            (checkedChange)="tickResult(one.value, $event)"
          />
        }
      </fieldset>

      <app-date-field
        label="Printed from"
        optional
        [value]="draft().from || null"
        (valueChange)="change({ from: $event ?? '' })"
      />

      <app-date-field
        label="Printed until"
        optional
        [value]="draft().to || null"
        (valueChange)="change({ to: $event ?? '' })"
      />

      <app-checkbox-field
        [label]="'Needs you ' + data.counts.needs"
        [checked]="draft().needs"
        (checkedChange)="change({ needs: $event })"
      />

      <app-checkbox-field
        [label]="'Without a model ' + data.counts.unlinked"
        [checked]="draft().unlinked"
        (checkedChange)="change({ unlinked: $event })"
      />

      <app-checkbox-field
        [label]="'Entered by you ' + data.counts.hand"
        [checked]="draft().hand"
        (checkedChange)="change({ hand: $event })"
      />

      <button surfaceOther type="button" class="btn" (click)="draft.set(none)">Clear</button>

      <button surfaceMain type="button" class="btn pri" (click)="surface.close(draft())">
        Show prints
      </button>
    </app-surface-frame>
  `,
})
class FilterPrints {
  protected readonly surface = injectSurface<FilterData, PrintFilterChoice>();

  protected readonly data = this.surface.data;

  protected readonly none = NO_FILTERS;

  protected readonly draft = signal<PrintFilterChoice>(this.surface.data.choice);

  protected tickResult(value: string, isTicked: boolean): void {
    const others = this.draft().result.filter((one) => one !== value);

    this.change({ result: isTicked ? [...others, value] : others });
  }

  protected change(changes: Partial<PrintFilterChoice>): void {
    this.draft.update((draft) => ({ ...draft, ...changes }));
  }
}

export function openPrintFilters(
  surfaces: Surfaces,
  origin: HTMLElement,
  data: FilterData,
): Promise<PrintFilterChoice | undefined> {
  return surfaces.open<FilterPrints, FilterData, PrintFilterChoice>(FilterPrints, {
    kind: 'popover',
    title: 'Filter prints',
    origin,
    data,
  }).closed;
}
