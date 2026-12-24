/** The label sheet and where on it printing starts (H10, H25.3). */
import { Component, computed, inject, input, model } from '@angular/core';

import { Viewport } from '../../../core/shell/viewport';
import { SelectField } from '../../../shared/ui/forms/fields/select-field';
import { SHEETS, SheetId, labelsPerPage, sheetById } from './label-sheets';

@Component({
  selector: 'app-label-paper',
  imports: [SelectField],
  host: { class: 'col g16' },
  template: `
    <h2 class="t2">Paper</h2>

    <app-select-field
      label="Label sheet"
      failedText="The label sheets didn’t load"
      [options]="sheetOptions"
      [value]="sheetId()"
      (valueChange)="choose($event)"
    />

    @if (sheet().hasFirstFree) {
      <div class="field">
        <label for="first-free">First free label on the sheet</label>

        <div class="row g8">
          <span class="input w-24">
            <input
              id="first-free"
              type="text"
              inputmode="numeric"
              autocomplete="off"
              [value]="firstText()"
              [attr.aria-invalid]="isWrong() || null"
              aria-describedby="first-free-text"
              (input)="firstText.set($any($event.target).value)"
            />
          </span>

          <span class="m">of {{ perPage() }}</span>
        </div>

        @if (isWrong()) {
          <p class="err-t" id="first-free-text">
            This sheet has {{ perPage() }} labels. Enter 1 to {{ perPage() }}.
          </p>
        } @else {
          <p class="s m" id="first-free-text">
            For a sheet you already used.
            {{ viewport.isPhone() ? '' : 'Printing starts here.' }}
          </p>
        }
      </div>
    }
  `,
})
export class LabelPaper {
  readonly sheetId = model.required<SheetId>();

  readonly firstText = model.required<string>();

  readonly isWrong = input.required<boolean>();

  protected readonly viewport = inject(Viewport);

  protected readonly sheetOptions = SHEETS.map((sheet) => ({ value: sheet.id, text: sheet.name }));

  protected readonly sheet = computed(() => sheetById(this.sheetId()));

  protected readonly perPage = computed(() => labelsPerPage(this.sheet()));

  protected choose(sheet: SheetId | null): void {
    if (sheet) {
      this.sheetId.set(sheet);
    }
  }
}
