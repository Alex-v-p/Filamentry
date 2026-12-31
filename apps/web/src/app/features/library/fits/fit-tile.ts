/**
 * The tile of a model that fits: the library's tile with the fit instead of the status line.
 *
 * It extends the tile and uses its template, because the tile takes no status from outside.
 */
import { Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Status } from '../../../shared/ui/feedback';
import { FilamentDot } from '../../../shared/ui/filament';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { LongPress } from '../tiles/long-press';
import { MarkedText } from '../tiles/marked-text';
import { ModelPreview } from '../tiles/model-preview';
import { ModelTile } from '../tiles/model-tile';
import { planWarnings } from '../tiles/plan-warning';
import { MaterialVerdict, fitStatus } from './fit-words';

@Component({
  selector: 'app-fit-tile',
  imports: [DemoMark, FilamentDot, Icon, LongPress, MarkedText, ModelPreview, RouterLink, Status],
  templateUrl: '../tiles/model-tile.html',
  host: { class: 'block min-w-0' },
})
export class FitTile extends ModelTile {
  readonly verdict = input<MaterialVerdict | null>(null);

  readonly loadedOnly = input(false);

  /** Until the verdict arrives the status is a grey line. */
  protected override readonly status = computed(() => {
    const verdict = this.verdict();

    return verdict ? fitStatus(verdict, this.loadedOnly()) : null;
  });

  protected override readonly warnings = computed(() =>
    this.verdict()?.state === 'fits' ? planWarnings(this.facts()) : [],
  );
}
