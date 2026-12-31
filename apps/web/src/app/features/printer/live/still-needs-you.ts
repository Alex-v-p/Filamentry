/** The note about prints that wait for the owner. */
import { Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../../../shared/ui/icon/icon';
import { printerLinks } from '../printer-links';
import type { PrinterPageData } from './page-types';
import { printName } from './words';

@Component({
  selector: 'app-still-needs-you',
  imports: [Icon, RouterLink],
  host: { class: 'block' },
  template: `
    <a class="note min-h-11" [class.warn]="!stockOnly()" [routerLink]="link()">
      <app-icon [name]="stockOnly() ? 'info' : 'warn'" />

      <span class="grow">
        <b>{{ heading() }}</b>

        @if (reason(); as reason) {
          <span class="max-md:hidden"> {{ reason }}</span>
        }
      </span>

      <app-icon name="right" />
    </a>
  `,
})
export class StillNeedsYou {
  readonly page = input.required<PrinterPageData>();

  private readonly only = computed(() => this.page().needs_you_print);

  protected readonly stockOnly = computed(() => {
    const result = this.only()?.owner_result;
    return result != null && result !== 'unknown';
  });

  protected readonly heading = computed(() => {
    const only = this.only();
    if (!only) {
      return `${this.page().needs_you} prints to review.`;
    }

    return this.stockOnly()
      ? `Optional stock review · ${printName(only)}`
      : `${printName(only)} still needs you.`;
  });

  protected readonly reason = computed(() => {
    if (!this.only()) {
      return null;
    }

    const colours = this.page()
      .needs_you_spools.map((spool) => spool.colour_name?.toLowerCase() ?? spool.label)
      .join(' and ');

    if (colours) {
      return `How much ${colours} it used is unknown.`;
    }

    return this.stockOnly() ? 'Filament use is open.' : 'Not confirmed yet.';
  });

  protected readonly link = computed(() => {
    const only = this.only();

    return only ? printerLinks.confirmPrint(only.id) : printerLinks.confirm;
  });
}
