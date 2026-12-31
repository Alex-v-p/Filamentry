import { Component, input } from '@angular/core';

import { FilamentDot } from '../filament/filament-dot';
import { SpoolGlyph } from '../filament/spool-glyph';
import { Icon } from '../icon/icon';
import { PickPicture } from './pick-list-types';

@Component({
  selector: 'app-pick-picture',
  imports: [FilamentDot, Icon, SpoolGlyph],
  host: { class: 'inline-flex flex-none' },
  template: `
    @let shown = picture();

    @switch (shown.kind) {
      @case ('spool') {
        <app-spool-glyph
          [size]="40"
          [colour]="shown.colour"
          [netGrams]="shown.netGrams"
          [fullGrams]="shown.fullGrams ?? 1000"
        />
      }

      @case ('dot') {
        <app-filament-dot [colour]="shown.colour" />
      }

      @case ('icon') {
        <app-icon [name]="shown.name" />
      }
    }
  `,
})
export class PickPictureView {
  readonly picture = input.required<PickPicture>();
}
