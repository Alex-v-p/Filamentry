/** "Keep recent pictures" and "Keep pictures with an alert" (C23.1 to C23.3). */
import { Component, computed, signal } from '@angular/core';
import { Observable } from 'rxjs';

import { ApiProblem } from '../../../core/api/problem';
import { RadioField } from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOpener,
  SurfaceOther,
  injectSurface,
} from '../../../shared/ui/surface';
import { injectDialogSave } from './dialog-save';

export interface KeepData {
  /** The question and the group of choices. */
  title: string;

  current: number;

  choices: readonly { value: number; text: string }[];

  /** How many older alerts would lose pictures with this choice; null when it never asks. */
  goes: ((value: number) => Promise<number>) | null;

  send: (value: number, idempotencyKey: string) => Observable<unknown>;

  /** It is stored: read again. */
  done: () => void;
}

@Component({
  selector: 'app-keep-dialog',
  imports: [RadioField, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [problem]="saving.problem()" [unsaved]="unsaved()">
      @if (goes()) {
        <p>
          Pictures of {{ goes() }} older {{ goes() === 1 ? 'alert is' : 'alerts are' }} deleted now.
          This can’t be undone. The alerts themselves stay.
        </p>
      } @else {
        <div [attr.inert]="saving.unanswered() ? '' : null">
          <app-radio-field
            hideLabel
            [label]="data.title"
            [choices]="data.choices"
            [(value)]="chosen"
          />
        </div>
      }

      <button surfaceOther type="button" class="btn" (click)="back()">
        {{ saving.unanswered() ? 'Close' : goes() ? keepText : 'Cancel' }}
      </button>

      <!-- One element for both, because the frame takes only one main button. -->
      <span surfaceMain class="contents">
        @if (saving.unanswered()) {
          <button
            type="button"
            class="btn pri"
            data-check-again
            [attr.aria-busy]="saving.isChecking() || null"
            (click)="saving.checkAgain()"
          >
            Check again
          </button>
        } @else {
          <button
            type="button"
            class="btn"
            [class]="goes() ? 'danger' : 'pri'"
            [attr.aria-busy]="surface.saving() || null"
            (click)="save()"
          >
            {{ goes() ? 'Delete and save' : 'Save' }}
          </button>
        }
      </span>
    </app-surface-frame>
  `,
})
class KeepDialog {
  protected readonly surface = injectSurface<KeepData, true>();

  protected readonly data = this.surface.data;

  protected readonly saving = injectDialogSave(this.surface, {
    notDone: 'Not saved.',
    done: () => this.data.done(),
  });

  protected readonly chosen = signal<number | null>(this.data.current);

  /** Above 0: the question before pictures are deleted. */
  protected readonly goes = signal(0);

  protected readonly keepText = `Keep ${this.textOf(this.data.current)}`;

  protected readonly unsaved = computed(() =>
    this.saving.unanswered() || this.chosen() === this.data.current
      ? null
      : `You chose ${this.textOf(this.chosen())}.`,
  );

  protected back(): void {
    if (this.goes() && !this.saving.unanswered()) {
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

    if (!this.goes() && this.data.goes && !(await this.mayDelete(value, this.data.goes))) {
      return;
    }

    await this.saving.send((idempotencyKey) => this.data.send(value, idempotencyKey));
  }

  /** False while the question about pictures that would go stands, or when it can't be told. */
  private async mayDelete(
    value: number,
    goes: (value: number) => Promise<number>,
  ): Promise<boolean> {
    this.saving.refusal.set(null);
    this.surface.setSaving(true);

    try {
      const count = await goes(value);

      this.goes.set(count);

      return count === 0;
    } catch (error) {
      // Only a question was asked, so nothing can have been saved.
      const { detail } = ApiProblem.from(error);

      this.saving.refusal.set({
        title: 'Not saved.',
        text: detail || 'No answer from the server.',
      });

      return false;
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
