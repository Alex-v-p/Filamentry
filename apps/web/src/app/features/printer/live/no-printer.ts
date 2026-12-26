/** First use of the Printer page (J21). "Connect a printer" and the demo come with their pages. */
import { Component } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../../../shared/ui/icon/icon';
import { printerLinks } from '../printer-links';

@Component({
  selector: 'app-no-printer',
  imports: [Icon, RouterLink],
  host: { class: 'col g32' },
  template: `
    <div class="col g8 py-10">
      <h2 class="t2">No printer connected</h2>
      <p class="m">Filamentry only watches. It can’t start, pause or stop a print.</p>
      <p class="s m">
        The connection for a real Centauri Carbon 2 hasn’t been tested on a real printer yet.
      </p>
    </div>

    <hr class="rule" />

    <div class="row sp g24 wrap">
      <div class="col g4">
        <h2 class="t2">Without a printer</h2>
        <p class="m">
          Your library, filament and planner work. Log your prints by hand to keep the history and
          the filament right.
        </p>
      </div>

      <a class="btn" [routerLink]="links.log">
        <app-icon name="plus" />
        Log a print
      </a>
    </div>
  `,
})
export class NoPrinter {
  protected readonly links = printerLinks;
}
