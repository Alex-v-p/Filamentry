/** Why something can’t be undone. The time of a correction leads to its entry. */
import { Component, input, output } from '@angular/core';

import type { ReasonText } from '../data/undo-reasons';

@Component({
  selector: 'app-reason',
  template: `
    <span [textContent]="reason().before"></span>

    @if (reason().link; as link) {
      <button
        type="button"
        class="link min-h-6 border-0 bg-transparent p-0"
        data-reason-entry
        [textContent]="link.words"
        (click)="openEntry.emit(link.eventId)"
      ></button>
    }

    <span [textContent]="reason().after"></span>
  `,
})
export class Reason {
  readonly reason = input.required<ReasonText>();

  readonly openEntry = output<string>();
}
