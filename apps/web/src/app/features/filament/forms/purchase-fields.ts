/** Brand, family, finish, lot, price and what a full spool holds (H16.4, H18.1). */
import { Component, input, viewChild } from '@angular/core';
import { FieldTree, FormField } from '@angular/forms/signals';

import { GramsField, TextField } from '../../../shared/ui/forms';

@Component({
  selector: 'app-purchase-fields',
  imports: [FormField, GramsField, TextField],
  host: { class: 'col g16' },
  template: `
    <app-text-field label="Brand" optional [formField]="brand()" />

    <app-text-field label="Family" optional hint="Like Rapid PETG" [formField]="family()" />

    <app-text-field label="Finish" optional [formField]="finish()" />

    <app-text-field label="Lot" optional [formField]="lot()" />

    <app-text-field
      #priceField
      label="Price"
      optional
      inputmode="decimal"
      [hint]="priceHint()"
      [formField]="price()"
    />

    <app-grams-field label="Full spool holds" [formField]="full()" />
  `,
})
export class PurchaseFields {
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
