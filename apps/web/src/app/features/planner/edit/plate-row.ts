/** One plate on "What to print" (boards K1, K59, K60). Every choice is stored in the draft at once. */
import { Component, computed, inject, input, linkedSignal, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';
import { formatGrams } from '../../../core/format/grams';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { FilamentDot } from '../../../shared/ui/filament';
import {
  CheckGroupField,
  SegmentedField,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';
import { Icon } from '../../../shared/ui/icon/icon';
import { type MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { addFileFor, plannerLinks } from '../data/planner-links';
import { EnterFiguresDialog, type EnterFiguresData } from '../figures/enter-figures-dialog';
import { CopiesPicker } from '../pickers/copies-picker';
import { FilamentPicker, type FilamentRule } from '../pickers/filament-picker';
import { FitCheckPicker } from '../pickers/fit-check-picker';
import { type Overnight, OvernightPicker } from '../pickers/overnight-picker';
import { DraftActions } from './draft-actions';
import { estimateProblem, plateName, startedText } from './plate-words';

type EditPlate = components['schemas']['EditPlateView'];
type EditLine = components['schemas']['EditLineView'];

type Open = 'copies' | 'filament' | 'fit' | 'overnight' | 'after' | null;

@Component({
  selector: 'app-edit-plate-row',
  imports: [
    Button,
    CheckGroupField,
    CopiesPicker,
    FilamentDot,
    FilamentPicker,
    FitCheckPicker,
    Icon,
    OvernightPicker,
    RouterLink,
    SegmentedField,
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
  ],
  host: { class: 'panel col g12 p-4' },
  templateUrl: './plate-row.html',
})
export class PlateRow {
  private readonly api = inject(ApiClient);

  private readonly draft = inject(DraftActions);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly router = inject(Router);

  protected readonly connection = inject(Connection);

  readonly plate = input.required<EditPlate>();

  /** All plates of the project, for "Prints after" and fit checks. */
  readonly siblings = input.required<readonly EditPlate[]>();

  readonly projectId = input.required<string>();

  readonly modelId = input.required<string>();

  protected readonly open = signal<Open>(null);

  protected readonly spools = signal<{ id: string; name: string }[]>([]);

  /** The spool that "the same brand, family or finish" compares with. */
  private reference: string | null = null;

  private editedLine: EditLine | null = null;

  protected readonly name = computed(() => plateName(this.plate()));

  protected readonly problem = computed(() => estimateProblem(this.plate()));

  protected readonly started = computed(() => startedText(this.plate().status));

  protected readonly modelLink = computed(() => plannerLinks.model(this.modelId()));

  protected readonly neededChoices = [
    { value: 'needed', text: 'Needed' },
    { value: 'optional', text: 'Optional' },
  ];

  private readonly storedNeeded = computed(() =>
    this.plate().is_optional ? 'optional' : 'needed',
  );

  /** What the control shows: the click at once, the stored value again after a refusal. */
  protected readonly neededShown = linkedSignal<string>(() => this.storedNeeded());

  protected readonly grams = (value: string | null) =>
    value === null ? 'Unknown' : `≈${formatGrams(value)}`;

  protected readonly time = computed(() => {
    const duration = this.plate().duration_s;
    return duration === null ? 'Unknown' : `≈${formatDuration(duration)}`;
  });

  protected readonly filamentRule = signal<FilamentRule>({ kind: 'any' });

  protected readonly fitPlates = computed(() =>
    this.siblings()
      .filter((other) => other.plate_id !== this.plate().plate_id && other.can_be_changed)
      .map((other) => ({ runId: other.plate_id, name: plateName(other) })),
  );

  protected readonly waitingForMe = computed(() =>
    this.siblings()
      .filter((other) => other.waits_for_fit_of.includes(this.plate().plate_id))
      .map((other) => other.plate_id),
  );

  protected readonly overnight = computed<Overnight>(() => {
    const value = this.plate().overnight;

    return value === 'as_rules' ? 'rules' : value;
  });

  protected readonly afterChoices = computed(() =>
    this.siblings()
      .filter((other) => this.plate().can_go_after.includes(other.plate_id))
      .map((other) => ({ value: other.plate_id, text: plateName(other) })),
  );

  protected readonly after = signal<readonly string[]>([]);

  protected readonly overnightText = computed(() => {
    const value = this.plate().overnight;

    return value === 'always' ? 'Always overnight' : value === 'never' ? 'Never overnight' : null;
  });

  protected readonly afterText = computed(() => this.namesOf(this.plate().after_plate_ids));

  protected close(): void {
    this.open.set(null);
  }

  private readonly delta = signal(1);
  protected readonly copiesFeedback = new SubmitFeedback({
    validate: () => {
      const row = this.plate();
      const wanted = row.copies + this.delta();
      if (this.connection.isOffline()) {
        return [{ message: 'Connect to change copies.' }];
      }
      if (wanted < row.fewest_copies && row.fewest_copies > 0) {
        return [{ field: 'copies', message: 'Keep the copies that have started.' }];
      }
      if (wanted < 1 || wanted > 99) {
        const message = wanted < 1 ? 'Keep at least one copy.' : 'One plate can have up to 99 copies.';
        return [{ field: 'copies', message }];
      }
      return [];
    },
    submit: () => this.setCopies(this.plate().copies + this.delta()),
  });

  protected adjust(delta: number): void {
    this.delta.set(delta);
    void this.copiesFeedback.submit();
  }

  protected setCopies(copies: number): void {
    this.close();
    const previous = this.plate().copies;
    if (copies === previous) {
      return;
    }
    this.draft.change(
      { ...this.ids(), kind: 'copies', copies },
      `the copies of ${this.name()}`,
      {
        done: `${this.name()} · ${copies} ${copies === 1 ? 'copy' : 'copies'}`,
        undo: { ...this.ids(), kind: 'copies', copies: previous },
      },
    );
  }

  protected setNeeded(value: string | null): void {
    if (value === null) {
      return;
    }

    this.neededShown.set(value);
    this.draft.change(
      { ...this.ids(), kind: 'needed', is_optional: value === 'optional' },
      `whether ${this.name()} is needed`,
      undefined,
      () => this.neededShown.set(this.storedNeeded()),
    );
  }

  protected chooseFilament(line: EditLine): void {
    const runId = this.plate().run_ids[0];

    this.editedLine = line;

    if (!runId) {
      return;
    }

    this.api.get('/api/v1/planner/plates/{run_id}/spools', { path: { run_id: runId } }).subscribe({
      next: (view) => {
        const group = view.groups.find((one) => one.channel === line.channel) ?? view.groups[0];
        const choices = group?.choices ?? [];
        const planned =
          choices.find((one) => one.is_chosen) ?? choices.find((one) => one.is_planned);

        this.reference = planned?.spool.spool_id ?? null;
        this.spools.set(choices.map((one) => ({ id: one.spool.spool_id, name: one.spool.label })));
        this.filamentRule.set(this.ruleOf(line));
        this.open.set('filament');
      },
      error: () => this.toasts.error('The spools didn’t load. Nothing is changed.'),
    });
  }

  protected setFilament(rule: FilamentRule): void {
    const line = this.editedLine;

    this.close();

    if (!line) {
      return;
    }

    if (rule.kind === 'same' && !this.reference) {
      this.toasts.error('There is no spool to compare with yet. Choose one spool instead.');
      return;
    }

    const same: ('brand' | 'family' | 'finish')[] = [];

    if (rule.kind === 'same') {
      if (rule.brand) {
        same.push('brand');
      }

      if (rule.family) {
        same.push('family');
      }

      if (rule.finish) {
        same.push('finish');
      }
    }

    this.draft.change(
      {
        ...this.ids(),
        kind: 'filament',
        channel: line.channel,
        always_spool_id: rule.kind === 'spool' ? rule.spoolId : null,
        like_spool_id: rule.kind === 'same' ? this.reference : null,
        same,
      },
      `the filament of ${this.name()}`,
    );
  }

  protected setFitCheck(waiting: string[]): void {
    this.close();
    this.draft.change(
      { ...this.ids(), kind: 'fit_check', waiting_plate_ids: waiting },
      `the fit check of ${this.name()}`,
    );
  }

  protected setOvernight(value: Overnight): void {
    this.close();
    this.draft.change(
      { ...this.ids(), kind: 'overnight', overnight: value === 'rules' ? 'as_rules' : value },
      `overnight for ${this.name()}`,
    );
  }

  protected saveAfter(): void {
    this.close();
    this.draft.change(
      { ...this.ids(), kind: 'after', after_plate_ids: [...this.after()] },
      `what ${this.name()} prints after`,
    );
  }

  /** Board K26.7. */
  protected openOptions(origin: HTMLElement): void {
    const offline = this.connection.isOffline() ? 'Needs a connection' : undefined;
    const plate = this.plate();
    const file = addFileFor({ plate_id: plate.plate_id, model_id: this.modelId() });
    const entries: MenuEntry[] = [
      {
        text: 'Overnight',
        icon: 'clock',
        unavailable: offline,
        run: () => this.open.set('overnight'),
      },
      { text: 'Fit check', icon: 'ruler', unavailable: offline, run: () => this.open.set('fit') },
      {
        text: 'Prints after',
        icon: 'parts',
        unavailable: offline,
        run: () => {
          this.after.set(plate.after_plate_ids);
          this.open.set('after');
        },
      },
      {
        text: 'Another copy',
        icon: 'plus',
        unavailable: offline ?? (plate.copies >= 99 ? 'At most 99' : undefined),
        run: () => this.setCopies(plate.copies + 1),
      },
      'separator',
      {
        text: 'Enter an estimate',
        icon: 'scale',
        unavailable: offline,
        run: () => this.enterEstimate(origin),
      },
      {
        text: 'Add a sliced file',
        icon: 'folder',
        unavailable: offline,
        run: () => void this.router.navigate([file.path], { queryParams: file.query }),
      },
      'separator',
      {
        text: 'Remove from this plan',
        icon: 'x',
        danger: true,
        unavailable:
          offline ??
          (plate.can_be_removed
            ? undefined
            : this.siblings().length > 1
              ? 'A copy of it is already printed.'
              : 'This is the only plate. Stop the project instead.'),
        run: () => this.remove(),
      },
    ];

    openMenu(this.surfaces, {
      title: `Options for ${this.name()}`,
      heading: this.name(),
      origin,
      entries,
    });
  }

  private enterEstimate(origin: HTMLElement): void {
    this.surfaces.open<EnterFiguresDialog, EnterFiguresData>(EnterFiguresDialog, {
      kind: 'dialog',
      title: 'Enter an estimate',
      origin,
      data: { plateId: this.plate().plate_id, name: this.name() },
    });
  }

  private remove(): void {
    const freed = this.siblings().filter((other) =>
      other.waits_for_fit_of.includes(this.plate().plate_id),
    ).length;
    const waiting = freed === 1 ? '1 plate no longer waits' : `${freed} plates no longer wait`;
    const suffix = freed > 0 ? `. ${waiting} for it` : '';

    this.draft.change(
      { ...this.ids(), kind: 'removed', is_removed: true },
      `removing ${this.name()}`,
      {
        done: `${this.name()} removed${suffix}`,
        undo: { ...this.ids(), kind: 'removed', is_removed: false },
      },
    );
  }

  private ids() {
    return { project_id: this.projectId(), plate_id: this.plate().plate_id };
  }

  // ASSUMPTION(filament-rule-value): the page only gets the rule as words, such as "Always Black C".
  private ruleOf(line: EditLine): FilamentRule {
    if (line.rule.startsWith('Any ')) {
      return { kind: 'any' };
    }

    const spool = this.spools().find((one) => line.rule === `Always ${one.name}`);

    if (spool) {
      return { kind: 'spool', spoolId: spool.id };
    }

    return { kind: 'same', brand: false, family: false, finish: false };
  }

  private namesOf(plateIds: readonly string[]): string {
    return this.siblings()
      .filter((other) => plateIds.includes(other.plate_id))
      .map(plateName)
      .join(', ');
  }
}
