/**
 * "Choose another spool" for one plate or several (boards K27.1, K27.24 and K50.4). The server says
 * which spools hold them, and why the others don't.
 */
import { Component, computed, effect, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { Toasts } from '../../../shared/ui/toast';
import { Button } from '../../../shared/ui/button/button';
import {
  RadioField,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitSummary,
  type Choice,
} from '../../../shared/ui/forms';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import type { DraftChange } from '../messages/draft-changes';
import { plateName, spoolName } from '../plates/plate-row';
import { gramsDown, gramsUp } from '../plates/whole-grams';
import { filamentName, type FigureLine } from '../figures/plate-figures';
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
  /** Another filament than the plate is planned with: it needs the owner's OK and figures. */
  other?: OtherFilament;
  /** The OK, with the figures for it; null: back to the filament of the plate. */
  approval?: { material: string | null; colourName: string | null; estimateId: string } | null;
}

export interface OtherFilament {
  plate: components['schemas']['PlateView'];
  isOtherMaterial: boolean;
  /** Every colour of the plate, with this one filled in. */
  lines: FigureLine[];
  before: string;
}

const OTHER_WORDS = {
  other_colour: 'Another colour: needs your OK and new grams and print time',
  other_material: 'Another material: needs your OK and a new sliced file',
};

function isOther(choice: SpoolChoice): boolean {
  return choice.verdict === 'other_colour' || choice.verdict === 'other_material';
}

export function spoolChanges(data: SpoolChoiceData, chosen: readonly ChosenSpool[]): DraftChange[] {
  return data.runIds.flatMap((runId) =>
    chosen.flatMap((one) => {
      const about = { run_id: runId, channel: data.channels?.get(runId) ?? one.channel };
      const spool = { ...about, kind: 'spool' as const, spool_id: one.spoolId };

      if (one.approval === undefined) {
        return [spool];
      }

      return [
        spool,
        {
          ...about,
          kind: 'approval' as const,
          is_approved: one.approval !== null,
          material: one.approval?.material ?? null,
          colour_name: one.approval?.colourName ?? null,
          estimate_id: one.approval?.estimateId ?? null,
        },
      ];
    }),
  );
}

/**
 * Why a spool can't be chosen; undefined when it can. The OK for another filament is for one
 * planned print, so for several plates together it can't be given.
 */
export function refusalOf(choice: SpoolChoice, isOnePlate = false): string | undefined {
  switch (choice.verdict) {
    case 'fits':
      return undefined;

    case 'too_little':
      return choice.needed_g === null
        ? 'Enter the plate grams first'
        : choice.short_g
          ? `${gramsUp(choice.short_g)} short`
          : 'Too little filament';

    case 'in_use':
      return spoolInUseText('in_use', choice.in_use_by);

    case 'not_weighed':
      return 'Not weighed yet';

    case 'other_colour':
    case 'other_material':
      return isOnePlate ? undefined : `${OTHER_WORDS[choice.verdict]}. Choose one plate at a time`;
  }
}

export function spoolChoice(choice: SpoolChoice, isOnePlate = false): Choice<string> {
  const facts = [
    spoolName(choice.spool),
    choice.slot === null ? null : `slot ${choice.slot}`,
    choice.free_g === null ? 'free grams unknown' : `${gramsDown(choice.free_g)} free`,
    choice.is_planned ? 'planned now' : null,
    isOnePlate && isOther(choice) ? OTHER_WORDS[choice.verdict as keyof typeof OTHER_WORDS] : null,
  ];

  return {
    value: choice.spool.spool_id,
    text: facts.filter(Boolean).join(' · '),
    unavailable: refusalOf(choice, isOnePlate),
  };
}

@Component({
  selector: 'app-planner-spool-choice-dialog',
  imports: [
    Button,
    PreviewLines,
    RadioField,
    SubmitFeedbackDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  template: `
    <app-surface-frame
      [appSubmitFeedback]="feedback"
      [unsaved]="isChanged() ? 'You haven’t saved this choice.' : null"
    >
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

        @if (!groups().length) {
          <p>Enter a filament estimate first to see which spools fit.</p>
        } @else if (view.none_holds_all) {
          <p>No spool holds these together. Choose one plate at a time.</p>
        }

        @if (view.without_sample_spools > 0) {
          <p class="s m">without {{ view.without_sample_spools }} sample spools</p>
        }

        <app-planner-preview-lines [preview]="preview" notSaved="Nothing was saved." />

        @if (direct() && !isChanged()) {
          <p class="s m">Tap a matching spool to save it. Other filaments need your OK.</p>
        }
      } @else if (spools.status() === 'failed') {
        <p role="alert">{{ refused() ?? 'The spools didn’t load.' }}</p>
      } @else {
        <p class="m" role="status">Loading the spools</p>
      }

      @if (spools.data()) {
        <button appButton surfaceOther (click)="surface.requestClose()">Cancel</button>
      }

      <app-submit-summary surfaceNote [feedback]="feedback" />

      @if (
        groups().length && spools.data()?.none_holds_all === false && (!direct() || isChanged())
      ) {
        <button appButton surfaceMain kind="primary" (click)="feedback.submit()">
          {{ savesChoice() ? 'Save choice' : 'Compare plans' }}
        </button>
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

  private readonly isOnePlate = this.surface.data.runIds.length === 1;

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

  private readonly toasts = inject(Toasts);
  protected readonly picked = signal<Record<number, string>>({});

  protected readonly savesChoice = computed(
    () => this.isOnePlate && this.changed().length && this.changed().every((one) => !one.other),
  );
  protected readonly direct = computed(() => this.isOnePlate && this.groups().length === 1);

  protected readonly names = computed(() =>
    (this.spools.data()?.plates ?? []).map(plateName).join(', '),
  );

  protected readonly groups = computed(() =>
    (this.spools.data()?.groups ?? []).map((group) => ({
      channel: group.channel,
      label: [group.colour_name, group.material].filter(Boolean).join(' ') || 'Spool',
      before: group.choices.find((choice) => choice.is_chosen)?.spool.spool_id ?? null,
      chosen:
        group.choices.find((choice) => choice.is_chosen)?.spool.spool_id ??
        group.choices.find((choice) => choice.is_planned)?.spool.spool_id ??
        null,
      choices: group.choices.map((choice) => spoolChoice(choice, this.isOnePlate)),
    })),
  );

  private readonly changed = computed(() =>
    this.groups().flatMap((group): ChosenSpool[] => {
      const spoolId = this.picked()[group.channel];

      return spoolId && spoolId !== group.chosen
        ? [
            {
              channel: group.channel,
              spoolId,
              before: group.before,
              other: this.otherFilament(group.channel, spoolId),
            },
          ]
        : [];
    }),
  );

  /** Undefined: the spool holds what the plate is planned with. */
  private otherFilament(channel: number, spoolId: string): OtherFilament | undefined {
    const groups = this.spools.data()?.groups ?? [];
    const group = groups.find((one) => one.channel === channel);
    const choice = group?.choices.find((one) => one.spool.spool_id === spoolId);

    if (!group || !choice || !isOther(choice)) {
      return undefined;
    }

    return {
      plate: this.spools.data()!.plates[0],
      isOtherMaterial: choice.verdict === 'other_material',
      lines: groups.map((one) => {
        const { material, colour_name } = one.channel === channel ? choice : one;

        return { channel: one.channel, material, colour_name };
      }),
      before: filamentName(group),
    };
  }

  protected readonly isChanged = computed(() => this.changed().length > 0);

  protected readonly feedback = new SubmitFeedback({
    validate: () => (this.isChanged() ? [] : [{ message: 'Choose another spool first.' }]),
    submit: () => this.done(),
  });

  /** Without figures for another filament there is nothing to calculate yet. */
  protected readonly preview = createDraftPreview(() =>
    this.direct() || this.changed().some((one) => one.other)
      ? []
      : spoolChanges(this.surface.data, this.changed()),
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
      if (
        this.direct() &&
        this.groups().some((group) => group.channel === channel && group.chosen === spoolId)
      ) {
        this.toasts.success('Already chosen');
        this.surface.close();
        return;
      }
      this.picked.update((picked) => ({ ...picked, [channel]: spoolId }));
      const [choice] = this.changed();
      if (this.direct() && choice && !choice.other) {
        this.surface.close([choice]);
      }
    }
  }

  private done(): void {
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
