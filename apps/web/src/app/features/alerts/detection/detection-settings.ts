/** The settings of Camera detection, which save at once, and how long pictures stay (C4, C23). */
import { Component, computed, inject, input, output, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { firstValueFrom, tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { SegmentedField, createImmediateSave } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { detectionLinks } from './detection-links';
import {
  DetectionPageView,
  KEEP_CHOICES,
  PERSISTENCE,
  SENSITIVITY_WORDS,
  Sensitivity,
  isSampleRun,
  keepWords,
  megabytes,
  persistenceWords,
  recentTime,
  sensitivityWords,
  settingsBlock,
  watchWords,
} from './detection-words';
import { openKeepDialog } from './keep-dialog';

const RECENT_CHOICES_S = [600, 1800, 7200];

/** "Sensitivity is now High", "Saved, 5 pictures in a row". */
function savedWords(before: Values, after: Values): string {
  if (before.sensitivity !== after.sensitivity) {
    return `Sensitivity is now ${SENSITIVITY_WORDS[after.sensitivity]}`;
  }

  const pictures = PERSISTENCE.find((one) => one.value === after.persistence_s)?.text;

  return before.persistence_s !== after.persistence_s && pictures ? `Saved, ${pictures}` : 'Saved';
}

type Values = Pick<
  DetectionPageView['settings'],
  'sensitivity' | 'persistence_s' | 'keep_recent_s'
>;

@Component({
  selector: 'app-detection-settings',
  imports: [RouterLink, SegmentedField],
  host: { class: 'col' },
  template: `
    @if (block(); as block) {
      <div class="panel col g8 mb-4 p-4">
        <h2 class="t3">{{ block.heading }}</h2>

        <p class="m">{{ block.text }}</p>
      </div>
    } @else if (current(); as own) {
      <div class="row sp g16 border-b border-line py-4">
        <div class="grow">
          <h2 class="t3" id="watch-label">Watch my prints</h2>

          <p class="s m">{{ watchText() }}</p>

          @if (watch.status() === 'checking') {
            <p class="s text-warn" role="status">No answer. Checking what is saved.</p>
          }

          @if (watch.status() === 'failed' && watch.problem(); as problem) {
            <p class="s text-warn" role="alert">
              Not saved, so it’s {{ watch.state() ? 'on' : 'off' }} again. {{ problem.detail }}
            </p>
          }
        </div>

        <button
          type="button"
          class="switch"
          role="switch"
          aria-labelledby="watch-label"
          [attr.aria-checked]="watch.state()"
          [attr.aria-disabled]="offline() || null"
          (click)="toggleWatch(own.blocked_by)"
        ></button>
      </div>

      @if (asksForTrial()) {
        <div class="panel col g8 my-4 p-4">
          <h2 class="t3">Let the camera watch your prints</h2>

          <p class="m">
            First a short trial shows how often it is right. Alerts stay off until you agree.
          </p>

          <a class="btn pri self-start" [routerLink]="links.trial">Start a trial</a>
        </div>
      }

      <div class="col g8 border-b border-line py-4">
        <h2 class="t3">Sensitivity</h2>

        <app-segmented-field
          hideLabel
          label="Sensitivity"
          [choices]="sensitivities"
          [unavailable]="watch.state() ? null : lockedText(sensitivityName())"
          [value]="values.state().sensitivity"
          (valueChange)="change({ sensitivity: $event! })"
        />

        @if (watch.state()) {
          <p class="s m">{{ sensitivityText() }}</p>

          @if (isSampleRun()) {
            <a class="btn sm self-start" [routerLink]="links.trial">Try it with my pictures</a>
          }
        }
      </div>

      <div class="col g8 border-b border-line py-4">
        <h2 class="t3">How long it must last</h2>

        <app-segmented-field
          hideLabel
          label="Pictures in a row"
          [choices]="persistence"
          [unavailable]="watch.state() ? null : lockedText(persistenceName())"
          [value]="values.state().persistence_s"
          (valueChange)="change({ persistence_s: $event! })"
        />

        @if (watch.state()) {
          <p class="s m">{{ persistenceText() }}</p>
        }
      </div>
    }

    @if (values.status() === 'checking') {
      <p class="s text-warn" role="status">No answer. Checking what is saved.</p>
    }

    @if (values.status() === 'failed' && values.problem(); as problem) {
      <p class="s text-warn" role="alert">Not saved, so it’s as before. {{ problem.detail }}</p>
    }

    <div class="row sp g16 border-b border-line py-4">
      <div class="grow">
        <h2 class="t3">Recent pictures</h2>

        <p class="s m">The last {{ recent() }}, then deleted.</p>
      </div>

      <button
        type="button"
        class="btn sm"
        aria-label="Change how long recent pictures are kept"
        [attr.aria-disabled]="offline() || null"
        (click)="changeRecent($event)"
      >
        Change
      </button>
    </div>

    <div class="row sp g16 border-b border-line py-4">
      <div class="grow">
        <h2 class="t3">Pictures with an alert</h2>

        <p class="s m">{{ keptText() }}</p>
      </div>

      @if (keeping.data()) {
        <button
          type="button"
          class="btn sm"
          aria-label="Change how long pictures with an alert are kept"
          [attr.aria-disabled]="offline() || null"
          (click)="changeKept($event)"
        >
          Change
        </button>
      }
    </div>
  `,
})
export class DetectionSettings {
  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly connection = inject(Connection);

  readonly page = input.required<DetectionPageView>();

  /** Something was saved; the page reads again. */
  readonly saved = output();

  /** The stored answer of a save, so that the next one starts from its version. */
  readonly answered = output<(data: DetectionPageView) => DetectionPageView>();

  /** A print runs now; turning detection off stops checking it. */
  private readonly isPrinting = computed(() => this.page().this_print !== null);

  protected readonly links = detectionLinks;

  protected readonly offline = computed(() => this.connection.isOffline());

  protected readonly asksForTrial = signal(false);

  /** The switch belongs to the printer source that is followed. */
  protected readonly current = computed(() => {
    const { source, switches } = this.page();

    return switches.find((one) => one.source === (source ?? 'own')) ?? null;
  });

  protected readonly block = computed(() => {
    const blockedBy = this.current()?.blocked_by ?? null;

    return this.page().source === null ? settingsBlock('no_printer') : settingsBlock(blockedBy);
  });

  protected readonly keeping = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/alerts/picture-keeping'),
  });

  protected readonly watch = createImmediateSave<boolean>({
    id: 'detection-switch',
    name: 'Watch my prints',
    current: () => this.current()?.is_on ?? false,
    version: () => this.current()?.version ?? null,
    send: (isOn, idempotencyKey) =>
      this.api
        .put('/api/v1/ai/detection/switch', {
          body: {
            source: this.current()!.source,
            is_on: isOn,
            version: this.current()!.version,
          },
          idempotencyKey,
        })
        .pipe(
          tap((result) => {
            this.answered.emit((data) => ({
              ...data,
              switches: data.switches.map((one) => (one.source === result.source ? result : one)),
            }));
            this.saved.emit();
            this.toasts.success(this.switchedWords(isOn), {
              action: { label: 'Undo', run: () => this.watch.set(!isOn) },
            });
          }),
        ),
  });

  protected readonly values = createImmediateSave<Values>({
    id: 'detection-settings',
    name: 'Camera detection settings',
    current: () => {
      const { sensitivity, persistence_s, keep_recent_s } = this.page().settings;

      return { sensitivity, persistence_s, keep_recent_s };
    },
    version: () => this.page().settings.version,
    same: (first, second) => JSON.stringify(first) === JSON.stringify(second),
    send: (values, idempotencyKey) =>
      this.api
        .put('/api/v1/ai/detection/settings', {
          body: { ...values, version: this.page().settings.version },
          idempotencyKey,
        })
        .pipe(
          tap((result) => {
            const before = this.page().settings;

            this.answered.emit((data) => ({ ...data, settings: result }));
            this.saved.emit();
            this.toasts.success(savedWords(before, result), {
              action: {
                label: 'Undo',
                run: () =>
                  this.values.set({
                    sensitivity: before.sensitivity,
                    persistence_s: before.persistence_s,
                    keep_recent_s: before.keep_recent_s,
                  }),
              },
            });
          }),
        ),
  });

  protected readonly sensitivities = (['low', 'normal', 'high'] as Sensitivity[]).map((value) => ({
    value,
    text: SENSITIVITY_WORDS[value],
  }));

  protected readonly persistence = PERSISTENCE;

  protected readonly watchText = computed(() =>
    watchWords(this.watch.state(), this.current()?.changed_at ?? null, this.page().source),
  );

  protected readonly sensitivityName = computed(
    () => SENSITIVITY_WORDS[this.values.state().sensitivity],
  );

  protected readonly sensitivityText = computed(() =>
    sensitivityWords(this.page().trial, this.values.state().sensitivity),
  );

  protected readonly isSampleRun = computed(() => isSampleRun(this.page().trial));

  protected readonly persistenceName = computed(
    () =>
      PERSISTENCE.find((one) => one.value === this.values.state().persistence_s)?.text ??
      'As saved',
  );

  protected readonly persistenceText = computed(() =>
    persistenceWords(this.values.state().persistence_s),
  );

  protected readonly recent = computed(() => recentTime(this.values.state().keep_recent_s));

  protected readonly keptText = computed(() => {
    const data = this.keeping.data();

    return data ? keepWords(data.keep_pictures_s) : 'Up to 10 per alert.';
  });

  private switchedWords(isOn: boolean): string {
    if (isOn) {
      return 'Detection is on';
    }

    return this.isPrinting()
      ? 'Detection is off, this print isn’t checked further'
      : 'Detection is off';
  }

  protected lockedText(chosen: string): string {
    return `${chosen}. Can be changed when detection is on.`;
  }

  protected toggleWatch(blockedBy: string | null): void {
    if (this.offline()) {
      return;
    }

    if (!this.watch.state() && blockedBy === 'trial_needed') {
      this.asksForTrial.set(true);
      return;
    }

    this.watch.set(!this.watch.state());
  }

  protected change(changes: Partial<Values>): void {
    this.values.set({ ...this.values.state(), ...changes });
  }

  protected changeRecent(event: Event): void {
    if (this.offline()) {
      return;
    }

    const sizes = this.page().expected_sizes;

    openKeepDialog(
      this.surfaces,
      {
        title: 'Keep recent pictures',
        current: this.values.state().keep_recent_s,
        choices: RECENT_CHOICES_S.map((seconds) => ({
          value: seconds,
          text: sizes[seconds]
            ? `${recentTime(seconds)}, about ${megabytes(sizes[seconds])}`
            : recentTime(seconds),
        })),
        goes: null,
        send: (seconds, idempotencyKey) =>
          this.api.put('/api/v1/ai/detection/settings', {
            body: {
              ...this.values.state(),
              keep_recent_s: seconds,
              version: this.page().settings.version,
            },
            idempotencyKey,
          }),
        done: () => this.saved.emit(),
      },
      event.currentTarget as HTMLElement,
    );
  }

  protected changeKept(event: Event): void {
    const data = this.keeping.data();

    if (!data || this.offline()) {
      return;
    }

    openKeepDialog(
      this.surfaces,
      {
        title: 'Keep pictures with an alert',
        current: data.keep_pictures_s ?? 0,
        choices: KEEP_CHOICES,
        goes: async (value) => {
          const preview = await firstValueFrom(
            this.api.get('/api/v1/alerts/picture-keeping/preview', {
              query: { keep_pictures_s: value || null },
            }),
          );

          return preview.alerts;
        },
        send: (value, idempotencyKey) =>
          this.api.put('/api/v1/alerts/picture-keeping', {
            body: { keep_pictures_s: value || null, version: data.version },
            idempotencyKey,
          }),
        done: () => {
          this.keeping.reload();
          this.toasts.success('Saved');
        },
      },
      event.currentTarget as HTMLElement,
    );
  }
}
