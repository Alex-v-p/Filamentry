/**
 * "Choose another spool" for one plate or several (boards K27.1, K27.24 and K50.4). The server says
 * which spools hold them, and why the others don't.
 */
import { Component, computed, effect, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import { RadioField, type Choice } from '../../../shared/ui/forms';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import type { DraftChange } from '../messages/draft-changes';
import { plateName, spoolName } from '../plates/plate-row';
import { gramsDown, gramsUp } from '../plates/whole-grams';
import { spoolInUseText } from '../text/spool-in-use';
import { createDraftPreview } from './draft-preview';
import { PreviewLines } from './preview-lines';

type SpoolChoice = components['schemas']['SpoolChoiceView'];

export interface SpoolChoiceData {
  runIds: string[];
  /** For several plates the colour number of each one; they differ per file. */
  channels?: ReadonlyMap<string, number>;
}

export interface ChosenSpool {
  channel: number;
  spoolId: string;
  /** What it was, for Undo; null: the planner chose. */
  before: string | null;
}

export function spoolChanges(data: SpoolChoiceData, chosen: readonly ChosenSpool[]): DraftChange[] {
  return data.runIds.flatMap((runId) =>
    chosen.map((one) => ({
      kind: 'spool' as const,
      run_id: runId,
      channel: data.channels?.get(runId) ?? one.channel,
      spool_id: one.spoolId,
    })),
  );
}

/** Why a spool can't be chosen; undefined when it can. */
export function refusalOf(choice: SpoolChoice): string | undefined {
  switch (choice.verdict) {
    case 'fits':
      return undefined;

    case 'too_little':
      return choice.short_g ? `${gramsUp(choice.short_g)} short` : 'Too little filament';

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
    choice.free_g === null ? 'free grams unknown' : `${gramsDown(choice.free_g)} free`,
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
  imports: [Button, PreviewLines, RadioField, SurfaceFrame, SurfaceMain, SurfaceOther],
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

        <app-planner-preview-lines [preview]="preview" notSaved="Nothing was saved." />

        @if (mistake()) {
          <p class="err-t" role="alert">{{ mistake() }}</p>
        }
      } @else if (spools.status() === 'failed') {
        <p role="alert">{{ refused() ?? 'The spools didn’t load.' }}</p>
      } @else {
        <p class="m" role="status">Loading the spools</p>
      }

      @if (spools.data()) {
        <button appButton surfaceOther (click)="surface.requestClose()">Cancel</button>
      }

      @if (spools.data()?.none_holds_all === false) {
        <button appButton surfaceMain kind="primary" (click)="done()">Compare plans</button>
      }

      @if (spools.status() === 'failed' && refused() === null) {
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

  /** The server's own reason for saying no, such as two colours (K30.6). */
  protected readonly refused = computed(() => {
    const problem = this.spools.problem();

    return problem && problem.status >= 400 && problem.status < 500 ? problem.detail : null;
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

  protected readonly preview = createDraftPreview(() =>
    spoolChanges(this.surface.data, this.changed()),
  );

  private readonly isAsked = signal(false);

  constructor() {
    effect(() => {
      if (this.isAsked() && !this.preview.isBusy()) {
        this.isAsked.set(false);
        this.finish();
      }
    });
  }

  protected pick(channel: number, spoolId: string | null): void {
    if (spoolId) {
      this.picked.update((picked) => ({ ...picked, [channel]: spoolId }));
    }
  }

  protected done(): void {
    this.tried.set(true);

    if (!this.isChanged()) {
      return;
    }

    if (this.preview.isBusy()) {
      this.isAsked.set(true);
    } else {
      this.finish();
    }
  }

  private finish(): void {
    if (!this.preview.noPlan()) {
      this.surface.close(this.changed());
    }
  }
}
