import { Component, computed, inject, input, output } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { SaveActions } from '../../../core/saves/save-actions';
import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { SpoolChanges } from '../forms/spool-changes';
import type { SlotOut } from '../data/filament-types';
import { addressOf, slotName } from './slot-words';

/**
 * "Another colour reported" with its two buttons. On a computer it stands inside the slot card; on
 * a phone the page puts it under the four slots (H11.10, H31.12).
 */
@Component({
  selector: 'app-slot-colour-note',
  imports: [Button, Icon],
  host: { class: 'block' },
  template: `
    @if (place(); as place) {
      @if (place.colour_note && place.spool) {
        <div class="note warn">
          <app-icon name="warn" />

          <div class="col g8 grow">
            <div>
              <p class="b md:hidden">{{ name() }}, {{ place.spool.label }}</p>

              <p class="b">
                The printer says {{ name().toLowerCase() }} holds {{ place.colour_note }}
              </p>

              <p class="s">
                A colour can’t tell which spool it is, so nothing changed. Check the slot.
              </p>
            </div>

            <div class="row g8 flex-wrap">
              <button appButton small [unavailable]="isOffline()" (click)="keep()">
                {{ place.spool.label }} is right
              </button>

              <button appButton small [unavailable]="isOffline()" (click)="changeRequested.emit()">
                Change spool
              </button>
            </div>
          </div>
        </div>
      }
    }
  `,
})
export class SlotColourNote {
  readonly place = input.required<SlotOut>();

  readonly printerId = input.required<string>();

  readonly isOffline = input(false);

  readonly changeRequested = output<void>();

  /** "White is right" was saved. */
  readonly answered = output<void>();

  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly changes = inject(SpoolChanges);

  protected readonly name = computed(() => slotName(addressOf(this.place())));

  protected keep(): void {
    const place = this.place();
    const body = {
      printer_id: this.printerId(),
      slot_kind: place.slot_kind,
      channel: place.channel,
      spool_id: place.spool!.id,
      reported_colour: place.colour_note!,
    };

    void this.saves.run({
      doing: `keeping ${place.spool!.label} in ${this.name().toLowerCase()}`,
      notDone: 'The slot isn’t saved.',
      send: (idempotencyKey) =>
        this.api.put('/api/v1/filament/slots/colour-answer', { body, idempotencyKey }),
      done: (answer) => {
        const eventId = answer?.event_id;
        const slot = this.name().toLowerCase();

        this.changes.changed();
        this.answered.emit();

        return eventId
          ? {
              text: `${place.spool!.label} stays in ${slot}`,
              undo: this.changes.undo(eventId, `keeping ${place.spool!.label} in ${slot}`),
            }
          : undefined;
      },
    });
  }
}
