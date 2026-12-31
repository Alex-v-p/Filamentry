import { Component, input } from '@angular/core';

import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { Line, valueWords } from './answer-words';

@Component({
  selector: 'app-answer-line',
  imports: [DemoMark],
  template: `
    @for (part of line(); track $index) {
      @switch (part.type) {
        @case ('text') {
          <ng-container>{{ part.text }}</ng-container>
        }
        @case ('value') {
          <ng-container>{{ valueWords(part) }}</ng-container>
        }
        @case ('link') {
          <ng-container>{{ part.name }}</ng-container>
          @if (part.code) {
            <span class="whitespace-nowrap">&ngsp;{{ part.code }}</span>
          }

          <app-demo-mark [demo]="part.is_demo" />
        }
      }
    }
  `,
})
export class AnswerLine {
  readonly line = input.required<Line>();

  protected readonly valueWords = valueWords;
}
