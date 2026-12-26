import { Component, computed } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../../shared/ui/icon/icon';
import { currentPrinterStatus } from './current-printer-status';

/** The printer status on the phone's library page, placed there by the library. */
@Component({
  selector: 'app-phone-printer-bar',
  imports: [Icon, RouterLink],
  template: `
    @if (isShown()) {
      <a [routerLink]="status().link" class="row g8 panel min-h-11 px-3.5 py-2.5">
        <app-icon [name]="status().icon" [class.text-warn]="status().kind === 'unknown'" />

        <span class="grow s">
          <b [class.text-warn]="status().kind === 'unknown'">{{ status().title }}</b>

          @if (status().detail; as detail) {
            <span>{{ ', ' + detail }}</span>
          }
        </span>

        <app-icon name="right" />
      </a>
    }
  `,
  host: { class: 'block' },
})
export class PhonePrinterBar {
  protected readonly status = currentPrinterStatus();

  /** Nothing to say while idle, without a printer, or before the first answer. */
  protected readonly isShown = computed(() => ['unknown', 'active'].includes(this.status().kind));
}
