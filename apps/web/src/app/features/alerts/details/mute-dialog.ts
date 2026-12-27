/** "Mute this kind": for how long (C21.1, C21.2). Escape with another time chosen asks first. */
import { Component, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { RequestKey } from '../../../core/api/idempotency';
import { ServerClock } from '../../../core/format/server-clock';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOpener,
  SurfaceOther,
  SurfaceProblem,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { AlertActions } from '../data/alert-actions';
import type { AlertKind } from '../data/alert-types';
import { KIND_WORDS } from '../text/alert-text';
import { MuteChoice, morningWords, muteRequest } from './mute-until';

export interface MuteData {
  kind: AlertKind;
}

type KindChoiceRequest = components['schemas']['KindChoiceRequest'];

/** These are themselves the end of the print. */
const NEVER_UNTIL_PRINT_ENDS: AlertKind[] = ['printer_failure', 'ended'];

@Component({
  selector: 'app-mute-dialog',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [problem]="problem()" [unsaved]="unsaved()">
      @if (data.kind === 'printer_failure') {
        <p>
          A failed print then gives no number on the bell until muting ends. Then it comes back as
          new. Until then the bell says “1 failure while muted”, and the Printer page and Activity
          show it.
        </p>
      }

      <fieldset class="col g8">
        <legend class="sr">How long</legend>

        @for (option of options(); track option.value) {
          <label class="radio">
            <input
              type="radio"
              name="mute-time"
              [checked]="choice() === option.value"
              (change)="choice.set(option.value)"
            />

            <span>{{ option.text }}</span>
          </label>
        }
      </fieldset>

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        Cancel
      </button>

      <button
        surfaceMain
        type="button"
        class="btn pri"
        [attr.aria-busy]="surface.saving() || null"
        (click)="mute()"
      >
        Mute
      </button>
    </app-surface-frame>
  `,
})
export class MuteDialog {
  protected readonly surface = injectSurface<MuteData, true>();

  protected readonly data = this.surface.data;

  private readonly api = inject(ApiClient);

  private readonly actions = inject(AlertActions);

  private readonly toasts = inject(Toasts);

  private readonly serverClock = inject(ServerClock);

  private readonly printer = inject(PRINTER_STATUS_SOURCE);

  private readonly name = KIND_WORDS[this.data.kind].name;

  private readonly key = new RequestKey();

  private sent: { choice: MuteChoice; body: KindChoiceRequest } | null = null;

  private isUnanswered = false;

  protected readonly choice = signal<MuteChoice>('morning');

  protected readonly problem = signal<SurfaceProblem | null>(null);

  protected readonly unsaved = computed(() =>
    this.choice() === 'morning' ? null : `“${this.name}” isn’t muted yet.`,
  );

  /** The print that runs now, if one does. */
  private readonly runningPrint = signal<string | null>(null);

  /** The demo has the recording's clock. */
  private readonly nowMs = () =>
    Date.now() + (this.printer.snapshot()?.clockOffsetMs ?? this.serverClock.offsetMs());

  protected readonly options = computed(() => {
    const options: { value: MuteChoice; text: string }[] = [
      { value: 'hour', text: '1 hour' },
      { value: 'morning', text: morningWords(this.nowMs()) },
      { value: 'print', text: 'Until this print ends' },
      { value: 'until_on', text: 'Until I turn it on again' },
    ];

    return options.filter((option) => option.value !== 'print' || this.runningPrint() !== null);
  });

  constructor() {
    void this.findRunningPrint();
  }

  private async findRunningPrint(): Promise<void> {
    if (NEVER_UNTIL_PRINT_ENDS.includes(this.data.kind)) {
      return;
    }

    try {
      const watched = await firstValueFrom(this.api.get('/api/v1/inbox/watched'));
      const isPrinting = ['printing', 'paused'].includes(watched.printer?.state ?? '');

      this.runningPrint.set(isPrinting ? watched.detection.attempt_id : null);
    } catch {
      // Without it, the choice "Until this print ends" is left out.
    }
  }

  protected async mute(): Promise<void> {
    if (this.surface.saving()) {
      return;
    }

    this.surface.setSaving(true);
    this.problem.set(null);

    try {
      const choices = await firstValueFrom(this.api.get('/api/v1/alerts/kinds'));
      const version = choices.items.find((item) => item.kind === this.data.kind)?.version ?? 0;
      // The same choice again is the same request, so that a second try is never a second mute.
      if (this.sent?.choice !== this.choice()) {
        const request = muteRequest(this.choice(), this.nowMs(), this.runningPrint());

        this.sent = { choice: this.choice(), body: { muted: true, version, ...request } };
      }

      const body = this.sent.body;

      await firstValueFrom(
        this.api.put('/api/v1/alerts/kinds/{kind}', {
          path: { kind: this.data.kind },
          body,
          idempotencyKey: this.key.keyFor(body),
        }),
      );
    } catch (error) {
      this.showProblem(ApiProblem.from(error));
      return;
    } finally {
      this.surface.setSaving(false);
    }

    this.actions.changed();
    this.toasts.success(`“${this.name}” is muted`);
    this.surface.close(true);
  }

  private showProblem(problem: ApiProblem): void {
    // A refusal ends this request: the next try reads the version again. Without an answer the same
    // request is sent again, until an answer about its key.
    if (problem.isConnectionProblem) {
      this.isUnanswered = true;
    } else if (!this.isUnanswered || problem.isAboutKey) {
      this.isUnanswered = false;
      this.sent = null;
      this.key.reset();
    }

    this.problem.set(
      problem.isConnectionProblem
        ? { title: 'No answer. It may have worked.', tone: 'no-answer' }
        : { title: 'Not muted.', text: problem.detail },
    );
  }
}

/** True once the kind is muted. */
export async function openMuteDialog(
  surfaces: SurfaceOpener,
  kind: AlertKind,
  origin?: HTMLElement,
): Promise<boolean> {
  const dialog = surfaces.open<MuteDialog, MuteData, true>(MuteDialog, {
    kind: 'dialog',
    title:
      kind === 'printer_failure'
        ? 'Mute failures reported by the printer?'
        : `Mute “${KIND_WORDS[kind].name}”`,
    origin,
    data: { kind },
  });

  return (await dialog.closed) === true;
}
