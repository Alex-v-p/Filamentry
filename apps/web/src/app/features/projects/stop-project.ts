/** The question before a project is stopped (boards K27.13, K27.32 and K52.5). */
import { Component, computed, inject, signal } from '@angular/core';
import { of } from 'rxjs';

import { ApiClient } from '../../core/api/api-client';
import { PendingSaves } from '../../core/saves/pending-saves';
import type { SaveEnd, TrackedSave } from '../../core/saves/tracked-save';
import { Button } from '../../shared/ui/button/button';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  type SurfaceProblem,
  injectSurface,
} from '../../shared/ui/surface';
import { Toasts } from '../../shared/ui/toast';
import { type ProjectStopped, type StopPreview, stopQuestion } from './stop-words';

export interface StopProjectData {
  projectId: string;

  name: string;

  preview: StopPreview;

  /** It is stopped. Null when only that is known. */
  stopped: (answer: ProjectStopped | null) => void;

  reopen: () => void;
}

@Component({
  selector: 'app-stop-project',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [problem]="problem()">
      <p>{{ question() }}</p>

      <button
        appButton
        surfaceOther
        data-surface-focus
        [unavailable]="surface.saving()"
        (click)="surface.requestClose()"
      >
        {{ unanswered() ? 'Close' : 'Cancel' }}
      </button>

      <!-- One element for both, because the frame takes only one main button. -->
      <span surfaceMain class="contents">
        @if (unanswered()) {
          <button appButton kind="primary" [saving]="checking()" (click)="checkAgain()">
            Check again
          </button>
        } @else {
          <button
            appButton
            kind="danger"
            busyText="Stopping"
            [saving]="surface.saving()"
            (click)="stop()"
          >
            Stop project
          </button>
        }
      </span>
    </app-surface-frame>
  `,
})
export class StopProject {
  protected readonly surface = injectSurface<StopProjectData>();

  private readonly api = inject(ApiClient);

  private readonly pending = inject(PendingSaves);

  private readonly toasts = inject(Toasts);

  private readonly data = this.surface.data;

  private readonly preview = signal(this.data.preview);

  protected readonly question = computed(() => stopQuestion(this.preview()));

  /** The request that got no answer: nobody knows whether it worked. */
  protected readonly unanswered = signal<TrackedSave<ProjectStopped> | null>(null);

  protected readonly checking = signal(false);

  private readonly refusal = signal<string | null>(null);

  protected readonly problem = computed<SurfaceProblem | null>(() => {
    if (this.surface.saving()) {
      return null;
    }

    if (this.unanswered()) {
      return {
        title: 'No answer. It may have worked.',
        text: 'Filamentry looks it up as soon as the server answers.',
        tone: 'no-answer',
      };
    }

    const why = this.refusal();

    return why ? { title: 'Nothing was stopped', text: why } : null;
  });

  protected async stop(): Promise<void> {
    if (this.surface.saving()) {
      return;
    }

    const path = { project_id: this.data.projectId };
    const body = { version: this.preview().version };
    const save = this.pending.start<ProjectStopped>({
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/items/{project_id}/stop', { path, body, idempotencyKey }),
      // The stored answer is the whole one.
      readSaved: (result) => of(result as unknown as ProjectStopped),
    });

    void save.ended.then((end) => this.settle(end));

    this.refusal.set(null);
    this.surface.setSaving(true);

    const end = await save.send();

    this.surface.setSaving(false);

    if (!end) {
      this.unanswered.set(save);
    }
  }

  protected async checkAgain(): Promise<void> {
    const save = this.unanswered();

    if (save && !this.checking()) {
      this.checking.set(true);
      await this.pending.lookUp(save);
      this.checking.set(false);
    }
  }

  /** The result is known, at once or by a look-up. */
  private settle(end: SaveEnd<ProjectStopped>): void {
    const isOpen = this.surface.isOpen();

    this.unanswered.set(null);

    if (end.kind === 'done' || end.kind === 'removed') {
      this.surface.close();
      this.data.stopped(end.kind === 'done' ? end.saved : null);
      return;
    }

    if (isOpen) {
      this.refusal.set(end.problem.detail);
      this.readAgain();
      return;
    }

    this.toasts.error(`${this.data.name} isn’t stopped. ${end.problem.detail}`, {
      action: { label: 'Open again', run: this.data.reopen },
    });
  }

  /** It can have changed on another device: the question then says what is true now. */
  private readAgain(): void {
    const path = { project_id: this.data.projectId };

    this.api.get('/api/v1/planner/items/{project_id}/stop', { path }).subscribe({
      next: (preview) => this.preview.set(preview),
      // The reason of the refusal is on screen already.
      error: () => undefined,
    });
  }
}
