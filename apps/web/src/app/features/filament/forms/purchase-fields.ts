/** Brand, family, finish, lot, price and what a full spool holds (H16.4, H18.1). */
import { Component, input, viewChild } from '@angular/core';
import { FieldTree, FormField } from '@angular/forms/signals';

import { SubmitFieldDirective, TextField } from '../../../shared/ui/forms';
import { SpoolGramsField } from './spool-grams-field';

@Component({
  selector: 'app-purchase-fields',
  imports: [FormField, SpoolGramsField, SubmitFieldDirective, TextField],
  host: { class: 'col g16' },
  template: `
    <app-text-field label="Brand" optional appSubmitField="brand" [formField]="brand()" />

    <app-text-field
      label="Family"
      optional
      hint="Like Rapid PETG"
      appSubmitField="family"
      [formField]="family()"
    />

    <app-text-field label="Finish" optional appSubmitField="finish" [formField]="finish()" />

    <app-text-field label="Lot" optional appSubmitField="lot" [formField]="lot()" />

    <app-text-field
      #priceField
      label="Price"
      optional
      inputmode="decimal"
      [hint]="priceHint()"
      appSubmitField="price"
      [formField]="price()"
    />

    @if (showFull()) {
      <app-spool-grams-field
        appSubmitField="full"
        label="Full spool holds"
        optional
        [formField]="full()"
      />
    }
  `,
})
export class PurchaseFields {
  readonly showFull = input(true);

  readonly brand = input.required<FieldTree<string>>();

  readonly family = input.required<FieldTree<string>>();

  readonly finish = input.required<FieldTree<string>>();

  readonly lot = input.required<FieldTree<string>>();

  readonly price = input.required<FieldTree<string>>();

  readonly full = input.required<FieldTree<string | null>>();

  readonly priceHint = input.required<string>();

  private readonly priceField = viewChild.required<TextField>('priceField');

  focusPrice(): void {
    this.priceField().focus();
  }
}
