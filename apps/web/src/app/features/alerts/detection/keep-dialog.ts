/** "Keep recent pictures" and "Keep pictures with an alert" (C23.1 to C23.3). */
import { Component, computed, signal } from '@angular/core';

import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { RadioField } from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOpener,
  SurfaceOther,
  SurfaceProblem,
  injectSurface,
} from '../../../shared/ui/surface';

export interface KeepData {
  /** The question and the group of choices. */
  title: string;

  current: number;

  choices: readonly { value: number; text: string }[];

  /** How many older alerts would lose pictures with this choice; null when it never asks. */
  goes: ((value: number) => Promise<number>) | null;

  save: (value: number, key: string) => Promise<void>;
}

@Component({
  selector: 'app-keep-dialog',
  imports: [RadioField, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [problem]="problem()" [unsaved]="unsaved()">
      @if (goes()) {
        <p>
          Pictures of {{ goes() }} older {{ goes() === 1 ? 'alert is' : 'alerts are' }} deleted now.
          This can’t be undone. The alerts themselves stay.
        </p>
      } @else {
        <app-radio-field
          hideLabel
          [label]="data.title"
          [choices]="data.choices"
          [(value)]="chosen"
        />
      }

      <button surfaceOther type="button" class="btn" (click)="back()">
        {{ goes() ? keepText : 'Cancel' }}
      </button>

      <button
        surfaceMain
        type="button"
        class="btn"
        [class]="goes() ? 'danger' : 'pri'"
        [attr.aria-busy]="surface.saving() || null"
        (click)="save()"
      >
        {{ goes() ? 'Delete and save' : 'Save' }}
      </button>
    </app-surface-frame>
  `,
})
class KeepDialog {
  protected readonly surface = injectSurface<KeepData, true>();

  protected readonly data = this.surface.data;

  private readonly key = new RequestKey();

  protected readonly chosen = signal<number | null>(this.data.current);

  /** Above 0: the question before pictures are deleted. */
  protected readonly goes = signal(0);

  protected readonly problem = signal<SurfaceProblem | null>(null);

  protected readonly keepText = `Keep ${this.textOf(this.data.current)}`;

  protected readonly unsaved = computed(() =>
    this.chosen() === this.data.current ? null : `You chose ${this.textOf(this.chosen())}.`,
  );

  protected back(): void {
    if (this.goes()) {
      this.goes.set(0);
      this.chosen.set(this.data.current);
    } else {
      this.surface.requestClose();
    }
  }

  protected async save(): Promise<void> {
    const value = this.chosen();

    if (value === null || this.surface.saving()) {
      return;
    }

    if (value === this.data.current) {
      this.surface.close(true);
      return;
    }

    this.surface.setSaving(true);
    this.problem.set(null);

    try {
      if (!this.goes() && this.data.goes) {
        const count = await this.data.goes(value);

        if (count > 0) {
          this.goes.set(count);
          return;
        }
      }

      await this.data.save(value, this.key.keyFor({ value }));
      this.surface.close(true);
    } catch (error) {
      const problem = ApiProblem.from(error);

      // Without an answer the same request is sent again, with the same key.
      if (!problem.isConnectionProblem) {
        this.key.reset();
      }

      this.problem.set(
        problem.isConnectionProblem
          ? { title: 'No answer. It may have worked.', tone: 'no-answer' }
          : { title: 'Not saved.', text: problem.detail },
      );
    } finally {
      this.surface.setSaving(false);
    }
  }

  private textOf(value: number | null): string {
    const choice = this.data.choices.find((one) => one.value === value);

    return choice?.text.split(',')[0].toLowerCase() ?? 'another time';
  }
}

export function openKeepDialog(surfaces: SurfaceOpener, data: KeepData, origin: HTMLElement): void {
  surfaces.open<KeepDialog, KeepData, true>(KeepDialog, {
    kind: 'dialog',
    title: data.title,
    origin,
    data,
  });
}
