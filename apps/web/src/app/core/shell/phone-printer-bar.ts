import { Component } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../../shared/ui/icon/icon';
import { currentPrinterStatus } from './current-printer-status';

/** The printer status on the phone's library page, placed there by the library. */
@Component({
  selector: 'app-phone-printer-bar',
  imports: [Icon, RouterLink],
  template: `
    <a routerLink="/printer" class="row g8 panel min-h-11 px-3.5 py-2.5">
      <app-icon [name]="status().icon" />

      <span class="grow s">
        <b>{{ status().title }}</b>
        @if (status().detail; as detail) {
          , {{ detail }}
        }
      </span>

      <app-icon name="right" />
    </a>
  `,
  host: { class: 'block' },
})
export class PhonePrinterBar {
  protected readonly status = currentPrinterStatus();
}
