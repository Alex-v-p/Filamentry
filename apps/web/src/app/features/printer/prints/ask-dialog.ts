/** A question before something changes: what it is about, what happens, and two buttons. */
import { Component } from '@angular/core';

import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';

export interface Question {
  title: string;

  rows?: readonly { name: string; value: string; note?: string }[];

  more?: number;

  text: string;

  keep: string;

  go: string;
}

@Component({
  selector: 'app-ask-dialog',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      @if (question.rows?.length) {
        <ul class="col g8">
          @for (row of question.rows; track $index) {
            <li class="row sp g12">
              <span>
                {{ row.name }}

                @if (row.note) {
                  <span class="s m block">{{ row.note }}</span>
                }
              </span>

              <b class="r">{{ row.value }}</b>
            </li>
          }

          @if (question.more) {
            <li>and {{ question.more }} more</li>
          }
        </ul>
      }

      <p class="m">{{ question.text }}</p>

      <button
        surfaceOther
        type="button"
        class="btn"
        data-surface-focus
        (click)="surface.requestClose()"
      >
        {{ question.keep }}
      </button>

      <button surfaceMain type="button" class="btn pri" (click)="surface.close(true)">
        {{ question.go }}
      </button>
    </app-surface-frame>
  `,
})
class AskDialog {
  protected readonly surface = injectSurface<Question, true>();

  protected readonly question = this.surface.data;
}

export async function ask(
  surfaces: Surfaces,
  question: Question,
  origin: HTMLElement,
): Promise<boolean> {
  const dialog = surfaces.open<AskDialog, Question, true>(AskDialog, {
    kind: 'dialog',
    title: question.title,
    origin,
    data: question,
    ignoreOutsideClick: true,
  });

  return (await dialog.closed) === true;
}
