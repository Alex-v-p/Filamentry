/** "In the printer": the slots and the spool holder; the cards are `SlotCard`s (A12, H11, H22). */
import { Component, computed, inject, input } from '@angular/core';
import { Router } from '@angular/router';

import { formatTime } from '../../../core/format/instant';
import { Viewport } from '../../../core/shell/viewport';
import { filamentLinks } from '../data/filament-links';
import { FilamentStore } from '../data/filament-store';
import type { FilamentSlots, SlotOut } from '../data/filament-types';
import { SlotCard } from '../slots/slot-card';
import { SlotColourNote } from '../slots/slot-colour-note';
import { SAMPLE_SLOTS_NOTE } from '../text/slot-text';

@Component({
  selector: 'app-slot-section',
  imports: [SlotCard, SlotColourNote],
  host: { class: 'col g16' },
  template: `
    <div class="row g8 wrap">
      <h2 class="t2 grow">In the printer</h2>

      <span class="s m">You set these. The app can’t see which spool is loaded.</span>
    </div>

    @if (slots().source === 'demo') {
      <p class="s m">{{ demoSlotsNote }}</p>
    }

    @if (unknownInUse(); as line) {
      <p class="s m">{{ line }}</p>
    }

    <div class="grid grid-cols-2 gap-4 min-[900px]:grid-cols-4">
      @for (place of slots().slots; track place.channel) {
        <app-slot-card
          [place]="place"
          [printerId]="slots().printer_id"
          [now]="slots().now"
          [activeIsFresh]="slots().active_is_fresh"
          [offlineSince]="offlineSince()"
          [spoolLink]="spoolLink(place)"
          (changeRequested)="change(place)"
          (changed)="store.reload()"
        />
      }
    </div>

    @if (viewport.isPhone()) {
      @for (place of notedPlaces(); track place.channel) {
        <app-slot-colour-note
          [place]="place"
          [printerId]="slots().printer_id"
          [isOffline]="offlineSince() !== null"
          (changeRequested)="change(place)"
          (answered)="store.reload()"
        />
      }
    }

    <app-slot-card
      [place]="slots().holder"
      [printerId]="slots().printer_id"
      [now]="slots().now"
      [activeIsFresh]="slots().active_is_fresh"
      [offlineSince]="offlineSince()"
      [spoolLink]="spoolLink(slots().holder)"
      (changeRequested)="change(slots().holder)"
      (changed)="store.reload()"
    />
  `,
})
export class SlotSection {
  readonly slots = input.required<FilamentSlots>();

  /** Without a connection, when the slots were read; else null. */
  readonly offlineSince = input<number | null>(null);

  protected readonly viewport = inject(Viewport);

  protected readonly store = inject(FilamentStore);

  protected readonly demoSlotsNote = SAMPLE_SLOTS_NOTE;

  private readonly router = inject(Router);

  protected readonly notedPlaces = computed(() =>
    [...this.slots().slots, this.slots().holder].filter((place) => place.colour_note !== null),
  );

  /** "Active slot unknown", said once under the heading (H31.13). */
  protected readonly unknownInUse = computed(() => {
    const slots = this.slots();
    const seenAt = slots.active_seen_at;

    if (slots.active_is_fresh || !seenAt || !slots.slots.length || this.offlineSince() !== null) {
      return null;
    }

    return `No status from the printer since ${formatTime(seenAt)}, so the slot in use is unknown`;
  });

  protected spoolLink(place: SlotOut): string | null {
    return place.spool ? filamentLinks.spool(place.spool.id) : null;
  }

  protected change(place: SlotOut): void {
    const address = place.slot_kind === 'external' ? 'holder' : place.channel!;

    void this.router.navigateByUrl(filamentLinks.slot(address));
  }
}
