import { Component, signal } from '@angular/core';

import { DateField } from '../../shared/ui/forms';
import { MenuEntry, injectSurface } from '../../shared/ui/surface';

/** P2.3: the fields of "Choose dates", with their calendars on top of the menu. */
@Component({
  selector: 'app-dates-demo',
  imports: [DateField],
  template: `
    <app-date-field label="From" [(value)]="from" />
    <app-date-field label="To" [(value)]="to" />

    <div class="row g8 sp">
      <button type="button" class="btn quiet sm" (click)="clear()">Clear</button>
      <button type="button" class="btn pri sm" (click)="menu.close()">Show results</button>
    </div>
  `,
  host: { class: 'col g12' },
})
class DatesDemo {
  protected readonly menu = injectSurface();

  protected readonly from = signal<string | null>('2026-01-05');

  protected readonly to = signal<string | null>('2026-01-14');

  protected clear(): void {
    this.from.set(null);
    this.to.set(null);
  }
}

export const WHEN_MENU: readonly MenuEntry[] = [
  { text: 'Any time', chosen: true },
  { text: 'Today', chosen: false },
  { text: 'Last 7 days', chosen: false },
  { text: 'Last 30 days', chosen: false },
  'separator',
  { text: 'Choose dates', icon: 'plan', step: { title: 'Choose dates', content: DatesDemo } },
];
