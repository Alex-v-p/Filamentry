import { Component, inject, signal } from '@angular/core';

import { Icon } from '../../shared/ui/icon/icon';
import {
  MenuEntry,
  PickListState,
  Surfaces,
  injectSurface,
  openPickList,
} from '../../shared/ui/surface';

const DAYS: PickListState<string> = {
  status: 'ready',
  options: ['Mon 5 Jan', 'Tue 6 Jan', 'Tue 13 Jan', 'Wed 14 Jan'].map((text) => ({
    value: text,
    text,
  })),
};

/** P2.3: the fields of "Choose dates". A short list stands in for the calendar of P6. */
@Component({
  selector: 'app-dates-demo',
  imports: [Icon],
  template: `
    @for (field of fields; track field.label) {
      <div class="field">
        <label [attr.for]="id + field.label">{{ field.label }}</label>

        <button
          type="button"
          class="input justify-between gap-2 text-left"
          aria-haspopup="listbox"
          aria-expanded="false"
          #control
          [id]="id + field.label"
          (click)="choose(field, control)"
        >
          <span class="row g8 min-w-0">
            <app-icon name="plan" />
            {{ field.day() }}
          </span>

          <app-icon name="down" />
        </button>
      </div>
    }

    <div class="row g8 sp">
      <button type="button" class="btn quiet sm" (click)="clear()">Clear</button>
      <button type="button" class="btn pri sm" (click)="menu.close()">Show results</button>
    </div>
  `,
  host: { class: 'col g12' },
})
class DatesDemo {
  private static count = 0;

  protected readonly menu = injectSurface();

  protected readonly id = `dates-demo-${(DatesDemo.count += 1)}-`;

  protected readonly fields = [
    { label: 'From', day: signal('Mon 5 Jan') },
    { label: 'To', day: signal('Wed 14 Jan') },
  ];

  private readonly surfaces = inject(Surfaces);

  protected async choose(field: DatesDemo['fields'][number], control: HTMLElement): Promise<void> {
    const list = openPickList(this.surfaces, {
      title: field.label,
      origin: control,
      state: signal(DAYS),
      chosen: field.day(),
    });
    const result = await list.closed;

    if (result && 'picked' in result) {
      field.day.set(result.picked);
    }
  }

  protected clear(): void {
    this.fields.forEach((field) => field.day.set('Choose a day'));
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
