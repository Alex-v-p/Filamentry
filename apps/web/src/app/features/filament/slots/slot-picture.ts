/** The picture of what a slot holds (A12, A15): the spool drawing, "Empty" or "Unknown". */
import { Component, computed, inject, input } from '@angular/core';

import { SpoolGlyph } from '../../../shared/ui/filament';
import { Icon } from '../../../shared/ui/icon/icon';
import { PhoneForm } from '../../../shared/ui/surface/phone-form';
import type { SlotOut } from '../data/filament-types';

@Component({
  selector: 'app-slot-picture',
  imports: [Icon, SpoolGlyph],
  host: { class: 'inline-flex flex-none' },
  template: `
    @if (place().spool; as spool) {
      <app-spool-glyph
        [size]="size()"
        [colour]="spool.colour_hex"
        [netGrams]="netGrams()"
        [reservedGrams]="reservedGrams()"
      />
    } @else {
      <span
        class="border-line-strong text-ink-2 flex items-center justify-center rounded-full border-2 border-dashed"
        [class.hatch]="place().content === 'unknown'"
        [style.width.px]="size()"
        [style.height.px]="size()"
        aria-hidden="true"
      >
        <!-- A phone draws the plain circle: the word stands beside it (A15). -->
        @if (!isPhone()) {
          @if (place().content === 'empty') {
            <app-icon name="plus" [size]="iconSize()" />
          } @else {
            <span class="bg-surface inline-flex rounded-full">
              <app-icon name="q" [size]="iconSize()" />
            </span>
          }
        }
      </span>
    }
  `,
})
export class SlotPicture {
  readonly place = input.required<SlotOut>();

  readonly size = input.required<number>();

  protected readonly isPhone = inject(PhoneForm).isPhone;

  protected readonly iconSize = computed(() => (this.size() > 60 ? 18 : 16));

  protected readonly netGrams = computed(() => {
    const net = this.place().amount?.net_g ?? null;

    return net === null ? null : Number(net);
  });

  protected readonly reservedGrams = computed(() => Number(this.place().amount?.reserved_g ?? 0));
}
