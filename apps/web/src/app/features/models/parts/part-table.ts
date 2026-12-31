/** The rows of parts that can be edited, on Q2 (saved in the draft) and in "Edit parts". */
import { Component, booleanAttribute, computed, inject, input, output } from '@angular/core';

import { Button } from '../../../shared/ui/button/button';
import { SelectField, StepperField, SubmitFieldDirective } from '../../../shared/ui/forms';
import { Icon } from '../../../shared/ui/icon/icon';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import type { SurfaceOpener } from '../../../shared/ui/surface/surface-types';
import { PURPOSE_CHOICES, PartKind, nameKey } from './part-words';

export interface PartTableRow {
  key: string;

  name: string;

  quantity: number | null;

  kind: PartKind;

  /** Short lines under the name, such as "From its name" or "Plates 03, 07". */
  notes: string[];
}

export interface PartRowChange {
  key: string;

  change: Partial<Pick<PartTableRow, 'name' | 'quantity' | 'kind'>>;
}

@Component({
  selector: 'app-part-table',
  imports: [Button, Icon, SelectField, StepperField, SubmitFieldDirective],
  host: { class: 'col g8' },
  template: `
    @for (row of rows(); track row.key) {
      <div
        class="panel grid gap-3 p-4 min-[640px]:grid-cols-[minmax(0,1fr)_12rem_9rem_auto] min-[640px]:items-start"
        role="group"
        [attr.aria-label]="row.name || 'Part without a name'"
      >
        <div class="col g4 min-w-0">
          <label class="field" [appSubmitField]="'parts.' + row.key + '.name'">
            <span class="lab">Name</span>

            <span class="input">
              <input
                type="text"
                maxlength="120"
                [value]="row.name"
                [attr.aria-invalid]="!sharedErrors() && !row.name.trim() ? true : null"
                (input)="
                  changed.emit({ key: row.key, change: { name: $any($event.target).value } })
                "
              />
            </span>
          </label>

          @if (!row.name.trim() && !sharedErrors()) {
            <p class="err-t" role="alert">Give this part a name.</p>
          } @else if (takenNames().get(nameKey(row.name)); as taken) {
            <p class="err-t" role="alert">There is already a part called {{ taken }}.</p>
          }

          @for (note of row.notes; track note) {
            <p class="s m">{{ note }}</p>
          }
        </div>

        <app-select-field
          label="Purpose"
          failedText="The purposes didn’t load"
          [options]="purposes"
          [value]="row.kind"
          (valueChange)="changed.emit({ key: row.key, change: { kind: $event ?? row.kind } })"
        />

        <app-stepper-field
          [appSubmitField]="'parts.' + row.key + '.quantity'"
          submitTarget="input"
          label="Needed"
          [least]="1"
          [most]="999"
          [value]="row.quantity"
          (valueChange)="changed.emit({ key: row.key, change: { quantity: $event } })"
        />

        @if (menu(); as entries) {
          @if (entries(row.key).length > 0) {
            <button
              appButton
              icon
              kind="quiet"
              class="justify-self-end min-[640px]:mt-6"
              [attr.aria-label]="'More for ' + row.name"
              (click)="openRowMenu(row, $event.currentTarget)"
            >
              <app-icon name="more" />
            </button>
          }
        }
      </div>
    }
  `,
})
export class PartTable {
  readonly rows = input.required<readonly PartTableRow[]>();

  readonly menu = input<((key: string) => MenuEntry[]) | null>(null);

  readonly changed = output<PartRowChange>();

  readonly sharedErrors = input(false, { transform: booleanAttribute });

  private readonly surfaces = inject(Surfaces);

  protected readonly purposes = PURPOSE_CHOICES;

  protected readonly nameKey = nameKey;

  /** The names that more than one row has, as the first of those rows writes it. */
  protected readonly takenNames = computed(() => {
    const first = new Map<string, string>();
    const taken = new Map<string, string>();

    for (const row of this.rows()) {
      const key = nameKey(row.name);
      const name = first.get(key);

      if (name === undefined) {
        first.set(key, row.name.trim());
      } else if (key) {
        taken.set(key, name);
      }
    }

    return taken;
  });

  protected openRowMenu(row: PartTableRow, origin: EventTarget | null): void {
    // "Edit parts" is a drawer, and a menu would else take its place.
    const overDrawer: SurfaceOpener = {
      open: (component, options) => this.surfaces.open(component, { ...options, keepsBelow: true }),
    };

    openMenu(overDrawer, {
      title: `More for ${row.name}`,
      origin: origin as HTMLElement,
      entries: this.menu()!(row.key),
    });
  }
}
