/** What a preview says under a picker, also why there is no plan (board K27.2). */
import { Component, computed, input } from '@angular/core';

import { formatDuration } from '../../../core/format/duration';
import { plateName } from '../plates/plate-row';
import type { DraftPreview } from './draft-preview';

@Component({
  selector: 'app-planner-preview-lines',
  host: { class: 'block' },
  template: `
    @if (preview().isBusy()) {
      <p class="m" role="status">Calculating</p>
    } @else if (refusal(); as why) {
      <div role="alert">
        <p class="err-t">{{ why.title }}</p>

        @if (why.reason) {
          <p>{{ why.reason }}</p>
        }

        <p>{{ notSaved() }}</p>
      </div>
    } @else if (preview().tookTooLong()) {
      <p class="m" role="status">This takes longer. Go on to see the new plan.</p>
    } @else if (preview().headline()) {
      <p role="status">{{ preview().headline() }}</p>
    }
  `,
})
export class PreviewLines {
  readonly preview = input.required<DraftPreview>();

  readonly notSaved = input.required<string>();

  protected readonly refusal = computed(() => {
    const noPlan = this.preview().noPlan();

    if (!noPlan) {
      return null;
    }

    const broken = noPlan.broken[0];
    const long = formatDuration(broken?.needed_s ?? null);

    return {
      title: broken ? `No plan is possible: ${plateName(broken.plate)}` : 'No plan is possible',
      // Only this rule has its sentence in the spec (D5, "A must rule").
      reason:
        broken?.rule === 'no_overnight' && long
          ? `It prints ${long} and prints may not run overnight.`
          : null,
    };
  });
}
