/** The licence of a model (M8.6, M8.7): a list, with a text of your own under "Other". */
import { Component, computed, linkedSignal, model } from '@angular/core';
import { FormValueControl } from '@angular/forms/signals';

import { SelectField, TextField } from '../../../shared/ui/forms';
import { FieldBase } from '../../../shared/ui/forms/fields/field-base';
import type { PickOption } from '../../../shared/ui/surface';

const OTHER = 'Other';

const LICENCES: readonly string[] = [
  'Own design',
  'CC BY 4.0',
  'CC BY-SA 4.0',
  'CC BY-NC 4.0',
  'Personal use only',
];

/** An empty text is a licence that nobody knows. */
const OPTIONS: readonly PickOption<string>[] = [
  ...LICENCES.map((licence) => ({ value: licence, text: licence })),
  { value: OTHER, text: OTHER },
  { value: '', text: 'Unknown' },
];

@Component({
  selector: 'app-licence-field',
  imports: [SelectField, TextField],
  host: { class: 'col g12' },
  template: `
    <app-select-field
      failedText="The licences didn’t load"
      [label]="label()"
      [options]="options"
      [value]="choice()"
      (valueChange)="choose($event)"
    />

    @if (isOther()) {
      <app-text-field
        label="Licence text"
        [value]="value()"
        [mistake]="shownError()"
        (valueChange)="value.set($event)"
        (touch)="leave()"
      />
    }
  `,
})
export class LicenceField extends FieldBase implements FormValueControl<string> {
  readonly value = model('');

  protected readonly options = OPTIONS;

  /** Stays while the text is being typed, also when it is empty for a moment. */
  protected readonly isOther = linkedSignal<string, boolean>({
    source: this.value,
    computation: (licence, previous) =>
      previous?.value === true || (licence !== '' && !LICENCES.includes(licence)),
  });

  protected readonly choice = computed(() => (this.isOther() ? OTHER : this.value()));

  protected choose(choice: string | null): void {
    // "Other" starts empty: the name of a known licence isn't a text of your own.
    this.value.set(choice === OTHER ? (this.isOther() ? this.value() : '') : (choice ?? ''));
    this.isOther.set(choice === OTHER);
  }
}
