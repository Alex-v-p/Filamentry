/** A question with two answers, such as before using a revision that did not fit (M20). */
import { Component } from '@angular/core';

import { Button } from '../../../shared/ui/button/button';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';

export interface Question {
  title: string;

  text: string;

  keep: string;

  /** `null`: it only says why something isn't possible. */
  confirm: string | null;
}

@Component({
  selector: 'app-question-dialog',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <p class="m">{{ question.text }}</p>

      <button surfaceOther appButton (click)="surface.close(false)">{{ question.keep }}</button>

      @if (question.confirm) {
        <button surfaceMain appButton kind="primary" (click)="surface.close(true)">
          {{ question.confirm }}
        </button>
      }
    </app-surface-frame>
  `,
})
class QuestionDialog {
  protected readonly surface = injectSurface<Question, boolean>();

  protected readonly question = this.surface.data;
}

/** True only when the second answer was chosen. */
export async function askQuestion(
  surfaces: Surfaces,
  question: Question,
  origin: HTMLElement,
): Promise<boolean> {
  const dialog = surfaces.open<QuestionDialog, Question, boolean>(QuestionDialog, {
    kind: 'dialog',
    title: question.title,
    origin,
    data: question,
  });

  return (await dialog.closed) === true;
}
