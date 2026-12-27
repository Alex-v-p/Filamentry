/**
 * "Choose another spool" for one plate or several (boards K27.1, K27.24 and K50.4). The server says
 * which spools hold them, and why the others don't.
 */
import { Component, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { formatGrams } from '../../../core/format/grams';
import { Button } from '../../../shared/ui/button/button';
import { RadioField, type Choice } from '../../../shared/ui/forms';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { plateName, spoolName } from '../plates/plate-row';
import { spoolInUseText } from '../text/spool-in-use';

type SpoolChoice = components['schemas']['SpoolChoiceView'];

export interface SpoolChoiceData {
  runIds: string[];
}

export interface ChosenSpool {
  channel: number;
  spoolId: string;
  /** What it was, for Undo; null: the planner chose. */
  before: string | null;
}

/** Why a spool can't be chosen; undefined when it can. */
export function refusalOf(choice: SpoolChoice): string | undefined {
  switch (choice.verdict) {
    case 'fits':
      return undefined;

    case 'too_little':
      return choice.short_g ? `${formatGrams(choice.short_g, 0)} short` : 'Too little filament';

    case 'in_use':
      return spoolInUseText('in_use', choice.in_use_by);

    case 'not_weighed':
      return 'Not weighed yet';

    // ASSUMPTION(other-colour): giving the OK and new figures (K27.27 to K27.29) isn't built here.
    case 'other_colour':
      return 'Another colour: needs your OK and new grams and print time';

    case 'other_material':
      return 'Another material: needs your OK and a new sliced file';
  }
}

export function spoolChoice(choice: SpoolChoice): Choice<string> {
  const facts = [
    spoolName(choice.spool),
    choice.slot === null ? null : `slot ${choice.slot}`,
    choice.free_g === null ? 'free grams unknown' : `${formatGrams(choice.free_g, 0)} free`,
    choice.is_planned ? 'planned now' : null,
  ];

  return {
    value: choice.spool.spool_id,
    text: facts.filter(Boolean).join(' · '),
    unavailable: refusalOf(choice),
  };
}

@Component({
  selector: 'app-planner-spool-choice-dialog',
  imports: [Button, RadioField, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [unsaved]="isChanged() ? 'You haven’t saved this choice.' : null">
      @if (spools.data(); as view) {
        <p class="s m">{{ names() }}</p>

        @for (group of groups(); track group.channel) {
          <app-radio-field
            [label]="group.label"
            [choices]="group.choices"
            [value]="picked()[group.channel] ?? group.chosen"
            (valueChange)="pick(group.channel, $event)"
          />
        }

        @if (view.none_holds_all) {
          <p>No spool holds these together. Choose one plate at a time.</p>
        }

        @if (view.without_sample_spools > 0) {
          <p class="s m">without {{ view.without_sample_spools }} sample spools</p>
        }

        @if (mistake()) {
          <p class="err-t" role="alert">{{ mistake() }}</p>
        }
      } @else if (spools.status() === 'failed') {
        <p role="alert">The spools didn’t load.</p>
      } @else {
        <p class="m" role="status">Loading the spools</p>
      }

      @if (spools.data()) {
        <button appButton surfaceOther (click)="surface.requestClose()">Cancel</button>
      }

      @if (spools.data()?.none_holds_all === false) {
        <button appButton surfaceMain kind="primary" (click)="done()">Compare plans</button>
      }

      @if (spools.status() === 'failed') {
        <button appButton surfaceOther (click)="spools.reload()">Try again</button>
      }
    </app-surface-frame>
  `,
})
export class SpoolChoiceDialog {
  protected readonly surface = injectSurface<SpoolChoiceData, ChosenSpool[]>();

  private readonly api = inject(ApiClient);

  protected readonly spools = createResource({
    params: () => this.surface.data.runIds,
    load: ([first, ...also]) =>
      this.api.get('/api/v1/planner/plates/{run_id}/spools', {
        path: { run_id: first },
        query: also.length > 0 ? { also } : {},
      }),
  });

  protected readonly picked = signal<Record<number, string>>({});

  private readonly tried = signal(false);

  protected readonly names = computed(() =>
    (this.spools.data()?.plates ?? []).map(plateName).join(', '),
  );

  protected readonly groups = computed(() =>
    (this.spools.data()?.groups ?? []).map((group) => ({
      channel: group.channel,
      label: [group.colour_name, group.material].filter(Boolean).join(' ') || 'Spool',
      chosen:
        group.choices.find((choice) => choice.is_chosen || choice.is_planned)?.spool.spool_id ??
        null,
      choices: group.choices.map(spoolChoice),
    })),
  );

  private readonly changed = computed(() =>
    this.groups().flatMap((group) => {
      const spoolId = this.picked()[group.channel];

      return spoolId && spoolId !== group.chosen
        ? [{ channel: group.channel, spoolId, before: group.chosen }]
        : [];
    }),
  );

  protected readonly isChanged = computed(() => this.changed().length > 0);

  protected readonly mistake = computed(() =>
    this.tried() && !this.isChanged() ? 'Choose another spool first.' : null,
  );

  protected pick(channel: number, spoolId: string | null): void {
    if (spoolId) {
      this.picked.update((picked) => ({ ...picked, [channel]: spoolId }));
    }
  }

  protected done(): void {
    this.tried.set(true);

    if (this.isChanged()) {
      this.surface.close(this.changed());
    }
  }
}
