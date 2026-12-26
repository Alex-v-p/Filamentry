import { Component } from '@angular/core';

import { Button } from '../../shared/ui/button/button';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../shared/ui/surface';
import { Surfaces } from '../../shared/ui/surface';

export interface Question {
  title: string;

  paragraphs: readonly string[];

  /** The button that goes on. */
  go: string;

  stay: string;
}

/** A question with two answers, such as "Turn AI off?". Escape and a click outside mean "stay". */
@Component({
  selector: 'app-ask-dialog',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <div class="col g12">
        @for (paragraph of surface.data.paragraphs; track $index) {
          <p [class]="$index > 0 ? 's m' : ''">{{ paragraph }}</p>
        }
      </div>

      <button surfaceOther appButton (click)="surface.requestClose()">
        {{ surface.data.stay }}
      </button>

      <button surfaceMain appButton kind="primary" (click)="surface.close(true)">
        {{ surface.data.go }}
      </button>
    </app-surface-frame>
  `,
})
export class AskDialog {
  protected readonly surface = injectSurface<Question, boolean>();
}

/** True when the owner chose to go on. */
export async function ask(surfaces: Surfaces, question: Question): Promise<boolean> {
  const dialog = surfaces.open<AskDialog, Question, boolean>(AskDialog, {
    kind: 'dialog',
    title: question.title,
    data: question,
  });

  return (await dialog.closed) === true;
}
