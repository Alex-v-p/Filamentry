/**
 * The place of an ended print in the side column, where the result form belongs. No page may open
 * that form yet, so this shows only what is certain: whose print it is and that nothing was taken
 * off a spool. The form, its buttons and "Later" come into this component.
 */
import { Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { printerLinks } from '../printer-links';
import type { PrintData } from './page-types';
import { printName } from './words';

@Component({
  selector: 'app-ended-print-place',
  imports: [RouterLink],
  host: { class: 'panel col g8 p-5' },
  template: `
    <h2 class="t2">
      <a class="link" [routerLink]="links.print(print().id)">{{ name() }}</a>
    </h2>

    <p>Not confirmed yet.</p>
    <p class="s m">Filament is only taken off a spool when you confirm.</p>
  `,
})
export class EndedPrintPlace {
  readonly print = input.required<PrintData>();

  protected readonly links = printerLinks;

  protected readonly name = computed(() => printName(this.print()));
}
