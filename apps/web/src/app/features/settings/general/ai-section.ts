import { Component, computed, inject, linkedSignal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { firstValueFrom, map, tap } from 'rxjs';

import { AiState } from '../../../core/ai/ai-state';
import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { BUILT_PAGES } from '../../../core/shell/built-pages';
import { Connection } from '../../../core/shell/connection';
import { LoadContent, LoadState } from '../../../shared/ui/feedback';
import { SwitchField, createImmediateSave } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { GuideLink } from '../../guide/guide-link';
import { ask } from '../ask-dialog';
import { SectionTitle } from '../section-title';
import { SettingRow } from '../setting-row';

type Controls = components['schemas']['ControlsOut'];

interface Switches {
  enabled: boolean;
  autoAccept: boolean;
}

function switchesOf(controls: Controls | undefined): Switches {
  return {
    enabled: controls?.enabled ?? false,
    autoAccept: controls?.auto_accept_tags ?? false,
  };
}

/** What the switch can’t bring yet; empty when everything is there. */
function missingText(): string {
  const missing = [
    BUILT_PAGES.ai ? null : 'written answers',
    BUILT_PAGES.searchByMeaning ? null : 'search by meaning',
    BUILT_PAGES.suggestedTags ? null : 'new tag suggestions',
  ].filter((name) => name !== null);

  return missing.length === 0 ? '' : `Not part of this version: ${missing.join(', ')}.`;
}

/** The two AI switches of the settings; the rest is on the AI settings page. */
@Component({
  selector: 'app-ai-section',
  imports: [GuideLink, LoadContent, LoadState, RouterLink, SectionTitle, SettingRow, SwitchField],
  host: { class: 'col g8' },
  template: `
    <div class="row sp">
      <h2 class="t2" appSectionTitle="ai">AI</h2>

      @if (pages.aiSettings) {
        <a class="link" routerLink="/settings/ai">All AI settings</a>
      }
    </div>

    @if (needsSetup()) {
      <p class="s m">AI is not set up</p>
      <app-guide-link section="ai" look="button" class="self-start"
        >How to set up AI</app-guide-link
      >
    } @else {
      <app-load-state
        variant="part"
        [resource]="controls"
        failedTitle="Your AI settings didn’t load"
        safeText="Nothing was changed."
        what="Loading your AI settings"
      >
        <ng-template appLoadContent>
          <app-setting-row title="Use AI" [text]="useText">
            <app-switch-field
              label="Use AI"
              hideLabel
              [(checked)]="showsEnabled"
              [saveStatus]="switches.status()"
              [saveProblem]="switches.problem()"
              [unavailable]="useUnavailable()"
              (checkedChange)="setEnabled($event)"
            />
          </app-setting-row>

          @if (pages.suggestedTags) {
            <app-setting-row
              title="Accept AI tags by themselves"
              text="Only tags. Each one is marked as AI and can be undone. Your own tags are never changed."
            >
              <app-switch-field
                label="Accept AI tags by themselves"
                hideLabel
                [(checked)]="showsAutoAccept"
                [saveStatus]="switches.status()"
                [saveProblem]="switches.problem()"
                [unavailable]="useUnavailable()"
                (checkedChange)="setAutoAccept($event)"
              />
            </app-setting-row>
          }
        </ng-template>
      </app-load-state>
    }
  `,
})
export class AiSection {
  protected readonly pages = BUILT_PAGES;

  protected readonly useText = ['Search, filament and planning work without it.', missingText()]
    .filter(Boolean)
    .join(' ');

  private readonly api = inject(ApiClient);

  private readonly ai = inject(AiState);

  protected readonly needsSetup = computed(
    () => this.ai.settings.data()?.node.state === 'not_configured',
  );

  protected readonly useUnavailable = computed(() => {
    if (this.connection.isOffline()) {
      return 'Needs a connection';
    }

    const settings = this.ai.settings.data();

    return settings ? null : 'Checking AI settings';
  });

  private readonly surfaces = inject(Surfaces);

  protected readonly connection = inject(Connection);

  protected readonly controls = createResource({
    params: () => (this.needsSetup() ? undefined : 'settings-ai'),
    load: () => this.api.get('/api/v1/ai/controls'),
  });

  /** One queue for both switches: they are one record with one version. */
  protected readonly switches = createImmediateSave<Switches>({
    id: 'settings-ai-switches',
    name: 'Your AI settings',
    current: () => switchesOf(this.controls.data()),
    version: () => this.controls.data()?.version ?? null,
    same: (first, second) =>
      first.enabled === second.enabled && first.autoAccept === second.autoAccept,
    send: (state, idempotencyKey) => {
      const store = this.controls.setter();
      const body = {
        ...this.controls.data()!,
        enabled: state.enabled,
        auto_accept_tags: state.autoAccept,
      };

      return this.api.put('/api/v1/ai/controls', { body, idempotencyKey }).pipe(
        tap(store),
        tap(() => this.ai.refresh()),
      );
    },
    readNewest: () => {
      const store = this.controls.setter();

      return this.api.get('/api/v1/ai/controls').pipe(
        tap(store),
        map((controls) => switchesOf(controls)),
      );
    },
  });

  /** What the switches show. They flip before the question, so "no" has to put them back. */
  protected readonly showsEnabled = linkedSignal(() => {
    const effective = this.ai.settings.data()?.ai_on;
    const enabled = this.switches.state().enabled;

    return (
      !this.useUnavailable() && (this.switches.status() === 'idle' ? effective === true : enabled)
    );
  });

  protected readonly showsAutoAccept = linkedSignal(() => this.switches.state().autoAccept);

  /** Turning AI off asks first, because running work stops (F23.11). */
  protected async setEnabled(enabled: boolean): Promise<void> {
    if (this.useUnavailable()) {
      return;
    }

    if (!enabled && !(await this.askToTurnOff())) {
      this.showsEnabled.set(this.switches.state().enabled);
      return;
    }

    this.switches.set({ ...this.switches.state(), enabled });
  }

  protected async setAutoAccept(autoAccept: boolean): Promise<void> {
    const agreed =
      !autoAccept ||
      (await ask(this.surfaces, {
        title: 'Accept AI tags without asking?',
        paragraphs: [
          'New tags from AI are added at once. Each one is marked as AI and can be undone. ' +
            'Tags you typed or locked never change. It only covers tags.',
        ],
        stay: 'Keep asking me',
        go: 'Accept them',
      }));

    if (!agreed) {
      this.showsAutoAccept.set(this.switches.state().autoAccept);
      return;
    }

    this.switches.set({ ...this.switches.state(), autoAccept });
  }

  private async askToTurnOff(): Promise<boolean> {
    const waiting = await this.waitingJobs();
    const cancelled =
      waiting === 0
        ? ''
        : waiting === 1
          ? ' 1 waiting job is cancelled.'
          : ` ${waiting} waiting jobs are cancelled.`;

    return ask(this.surfaces, {
      title: 'Turn AI off?',
      paragraphs: [
        'AI stops working. If it is checking the camera picture, the print running now is not ' +
          'checked further.',
        `Tags and summaries you accepted stay.${cancelled}`,
      ],
      stay: 'Keep AI on',
      go: 'Turn AI off',
    });
  }

  /** 0 also when it can't be read: the question then names no number. */
  private async waitingJobs(): Promise<number> {
    try {
      const status = await firstValueFrom(this.api.get('/api/v1/ai/status'));

      return Object.values(status.queued).reduce((sum, count) => sum + count, 0);
    } catch {
      return 0;
    }
  }
}
