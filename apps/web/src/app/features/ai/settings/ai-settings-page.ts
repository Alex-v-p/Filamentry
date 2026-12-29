import {
  Component,
  DestroyRef,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { AiSettings, AiState } from '../../../core/ai/ai-state';
import { pendingRun } from '../../../core/ai/run-follow';
import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { formatDateTime } from '../../../core/format/instant';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { Connection } from '../../../core/shell/connection';
import { PageChrome } from '../../../core/shell/page-chrome';
import { Button } from '../../../shared/ui/button/button';
import { LoadContent, LoadSkeleton, LoadState, SkeletonRows } from '../../../shared/ui/feedback';
import { SwitchField } from '../../../shared/ui/forms';
import { SampleMark } from '../../../shared/ui/numbers/sample-mark';
import { Surfaces } from '../../../shared/ui/surface';
import { GuideLink } from '../../guide/guide-link';
import { SettingRow } from '../../settings/setting-row';
import { AiSettingsActions } from './ai-settings-actions';
import { hours, openLimitsDialog } from './limits-dialog';
import { AiRunAction } from './run-action';
import { openCameraRun, openRunDetails } from './run-details';
import { RunRow, TASK, count, runProgress, runStatus } from './run-words';
import { settingsLinks } from './settings-links';
import { askToAcceptAiTags, askToTurnAiOff } from './settings-questions';
import {
  BLOCK_WORDS,
  PART_SWITCHES,
  STEP_LABELS,
  STEP_OUTCOMES,
  SettingSwitch,
  nodeState,
  providerReason,
  settingsUpdate,
  switchValue,
  testBlock,
} from './settings-words';

interface SwitchRow {
  key: SettingSwitch;
  label: string;
  hint?: string;
  reason: string | null;
}

@Component({
  selector: 'app-ai-settings-page',
  imports: [
    AiRunAction,
    Button,
    GuideLink,
    LoadContent,
    LoadSkeleton,
    LoadState,
    RouterLink,
    SampleMark,
    SettingRow,
    SkeletonRows,
    SwitchField,
  ],
  host: { class: 'col g32' },
  templateUrl: './ai-settings-page.html',
})
export class AiSettingsPage {
  private readonly api = inject(ApiClient);
  private readonly surfaces = inject(Surfaces);
  private readonly route = inject(ActivatedRoute);
  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef);
  private readonly injector = inject(Injector);

  protected readonly settings = inject(AiState).settings;
  protected readonly actions = inject(AiSettingsActions);
  protected readonly offline = inject(Connection).isOffline;
  protected readonly links = settingsLinks;
  protected readonly confirmation = signal(false);
  protected readonly allWaiting = signal(false);

  protected readonly dateTime = formatDateTime;
  protected readonly durationHours = hours;
  protected readonly count = count;
  protected readonly task = TASK;
  protected readonly progress = runProgress;
  protected readonly status = runStatus;
  protected readonly stepLabel = STEP_LABELS;
  protected readonly stepOutcome = STEP_OUTCOMES;
  protected readonly providerReason = providerReason;
  protected readonly switchValue = switchValue;

  protected readonly detection = createResource({
    params: () => true,
    load: () => withAnswerLimit(this.api.get('/api/v1/ai/detection/page')),
  });

  protected readonly latest = createResource({
    params: () => this.allWaiting(),
    load: (allWaiting) => withAnswerLimit(this.actions.latestRuns(allWaiting)),
    keepPrevious: true,
  });

  protected readonly groups = computed(() => {
    const data = this.latest.data();

    return data
      ? [
          { label: 'Running', runs: data.running },
          { label: 'Waiting', runs: data.waiting },
          { label: 'Stopped', runs: data.stopped_by_ai_off },
          { label: 'Recent', runs: data.recent },
        ]
      : [];
  });

  protected readonly hasRuns = computed(() => this.groups().some((group) => group.runs.length > 0));

  protected readonly recorded = computed(() => this.detection.data()?.source === 'demo');

  protected readonly camera = computed(() => {
    const page = this.detection.data();

    const source = page?.source ?? 'own';

    return page?.switches.find((item) => item.source === source);
  });

  protected readonly cameraReason = computed(() => {
    if (this.offline()) {
      return 'Needs a connection';
    }

    if (this.detection.data()?.source === null) {
      return BLOCK_WORDS.no_printer;
    }

    const camera = this.camera();
    const settings = this.settings.data();
    const part = settings?.parts.find(({ part }) => part === 'detection');
    const block = part?.blocked_by ?? camera?.blocked_by;

    if (block === 'test_failed' && settings) {
      return testBlock(settings, 'pictures');
    }

    return block ? BLOCK_WORDS[block] : null;
  });

  protected readonly canStartTrial = computed(
    () => this.cameraReason() === BLOCK_WORDS.trial_needed,
  );

  protected readonly health = computed(() => {
    const settings = this.settings.data();

    return settings ? nodeState(settings, this.settings.refreshFailed() || this.offline()) : null;
  });

  protected readonly needsSetup = computed(() => {
    const current = this.settings.data();

    return current?.node.state === 'not_configured';
  });

  protected readonly inactiveFeatures = computed(() =>
    this.switches().filter(({ key }) => key !== 'ai_on' && key !== 'tags_for_new_models'),
  );

  protected readonly switches = computed<SwitchRow[]>(() => {
    const settings = this.settings.data();

    if (!settings) {
      return [];
    }

    const tagsProblem = this.partReason(settings, 'tags');

    return [
      {
        key: 'ai_on',
        label: 'Use AI',
        hint: 'Search, filament and planning work without it.',
        reason: settings.node.state === 'not_configured' ? BLOCK_WORDS.not_set_up : null,
      },
      ...PART_SWITCHES.map((item) => ({ ...item, reason: this.partReason(settings, item.part) })),
      {
        key: 'tags_for_new_models',
        label: 'Suggest tags for new models',
        reason: null,
        hint:
          tagsProblem || !settings.tags_on
            ? 'Rules only.'
            : settings.sample_ai_on
              ? 'Your own models get tags from rules only.'
              : undefined,
      },
      {
        key: 'accept_ai_tags',
        label: 'Accept AI tags by themselves',
        hint: 'Only new AI tags. Each one is marked and can be undone.',
        reason: settings.tags_on ? tagsProblem : 'Needs Suggested tags',
      },
    ];
  });

  constructor() {
    inject(PageChrome).describe(() => ({ title: 'AI settings', up: settingsLinks.settings }));

    keepFresh(this.detection, { everyMs: 60_000 });
    keepFresh(
      {
        busy: this.latest.busy,
        reload: () => {
          if (this.groups().some((group) => group.runs.some(pendingRun))) {
            this.latest.reload();
          }
        },
      },
      { everyMs: 5_000 },
    );
    keepFresh(this.latest, { everyMs: 30_000 });

    let seenRevision = this.actions.revision();

    effect(() => {
      const revision = this.actions.revision();

      if (revision !== seenRevision) {
        seenRevision = revision;
        untracked(() => {
          this.detection.reload();
          this.latest.reload();
        });
      }
    });

    const run = this.route.snapshot.queryParamMap.get('run');

    if (run) {
      afterNextRender(() => openRunDetails(this.surfaces, run), { injector: this.injector });
    }

    this.reopenLimitsFromAddress();
  }

  private reopenLimitsFromAddress(): void {
    const router = inject(Router);
    const destroyRef = inject(DestroyRef);
    const query = toSignal(this.route.queryParamMap);
    const ready = computed(() => this.settings.data() !== undefined);

    effect(() => {
      if (query()?.get('limits') !== '1' || !ready()) {
        return;
      }

      untracked(() => {
        // Consume the recovery link once, so closing the dialog returns to the ordinary page.
        void router
          .navigate([], {
            relativeTo: this.route,
            queryParams: { limits: null },
            queryParamsHandling: 'merge',
            replaceUrl: true,
          })
          .then((navigated) => {
            const settings = this.settings.data();

            if (navigated && settings && !destroyRef.destroyed) {
              openLimitsDialog(this.surfaces, settings);
            }
          });
      });
    });
  }

  protected async changeSwitch(
    settings: AiSettings,
    row: SwitchRow,
    value: boolean,
    control: SwitchField,
  ): Promise<void> {
    const savedValue = switchValue(settings, row.key);

    // Resetting the model emits checkedChange as well. Only a new choice can be saved.
    if (value === savedValue) {
      return;
    }

    control.checked.set(savedValue);

    if (this.actions.busy() || this.confirmation() || this.offline() || row.reason) {
      return;
    }

    const needsConfirmation =
      (row.key === 'ai_on' && !value) || (row.key === 'accept_ai_tags' && value);

    if (needsConfirmation) {
      this.confirmation.set(true);
      const agreed =
        row.key === 'ai_on'
          ? await askToTurnAiOff(this.surfaces, this.detection.data()?.source)
          : await askToAcceptAiTags(this.surfaces);

      this.confirmation.set(false);

      if (!agreed) {
        return;
      }
    }

    const body = settingsUpdate(settings);
    body[row.key] = value;

    const saved = row.key === 'ai_on' ? `AI is ${value ? 'on' : 'off'}` : 'AI settings saved';

    this.actions.saveSettings(body, row.key, saved);
  }

  protected changeSample(settings: AiSettings): void {
    const on = settings.sample_ai_on && settings.ai_on;
    const body = { ...settingsUpdate(settings), sample_ai_on: !on };

    if (!on) {
      body.ai_on = true;
    }

    this.actions.saveSettings(body, 'sample_ai_on', `Sample AI is ${on ? 'off' : 'on'}`);
  }

  protected changeCamera(value: boolean, control: SwitchField): void {
    const camera = this.camera();

    if (camera && value !== camera.is_on) {
      control.checked.set(camera.is_on);

      if (!this.cameraReason() && !this.detection.refreshFailed()) {
        this.actions.switchCamera(camera, value);
      }
    }
  }

  protected changeLimits(settings: AiSettings, event: Event): void {
    openLimitsDialog(this.surfaces, settings, event.currentTarget as HTMLElement);
  }

  protected openDetails(run: RunRow, event: Event): void {
    const origin = event.currentTarget as HTMLElement;

    if (run.id) {
      openRunDetails(this.surfaces, run.id, origin);
    } else if (run.sort === 'camera_checks') {
      openCameraRun(this.surfaces, run, origin);
    }
  }

  protected showWaiting(): void {
    // The control will disappear after loading. Move focus only if the owner was still on it.
    const focused = this.element.nativeElement.querySelector('#show-all-waiting:focus');

    if (focused) {
      this.element.nativeElement.querySelector<HTMLElement>('#waiting-ai-runs')?.focus();
    }

    if (this.allWaiting()) {
      this.latest.reload();
    } else {
      this.allWaiting.set(true);
    }
  }

  private partReason(
    settings: AiSettings,
    part: (typeof PART_SWITCHES)[number]['part'],
  ): string | null {
    const feature = settings.parts.find((entry) => entry.part === part);

    if (feature?.blocked_by === 'test_failed' && part !== 'tags') {
      return testBlock(settings, part === 'meaning' ? 'meaning' : 'text');
    }

    if (feature?.blocked_by) {
      return BLOCK_WORDS[feature.blocked_by];
    }

    return feature ? null : 'Availability unknown';
  }
}
