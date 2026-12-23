/** The parts a caller gives to `app-data-table`, each as an `ng-template`. */
import { Directive, TemplateRef, inject, input } from '@angular/core';

export interface RowContext<Row> {
  $implicit: Row;
}

/** The picture before the name, on desktop and phone. */
@Directive({ selector: 'ng-template[appRowPicture]' })
export class RowPicture {
  readonly template = inject<TemplateRef<RowContext<unknown>>>(TemplateRef);
}

/** A cell that is more than text. The value is the column's key. */
@Directive({ selector: 'ng-template[appCell]' })
export class TableCell {
  readonly column = input.required<string>({ alias: 'appCell' });

  readonly template = inject<TemplateRef<RowContext<unknown>>>(TemplateRef);
}
