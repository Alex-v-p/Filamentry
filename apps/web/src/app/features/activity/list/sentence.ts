/**
 * A finished sentence of the server, part by part. Every text is bound to an element of its own:
 * the parts follow each other without spaces added, and none is changed.
 */
import { Component, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import type { SentencePart } from '../data/activity-types';
import { itemPage } from '../data/item-pages';

@Component({
  selector: 'app-sentence',
  imports: [RouterLink],
  template: `
    @for (part of parts(); track $index) {
      @switch (part.type) {
        @case ('text') {
          <span [textContent]="part.text"></span>
        }

        @case ('link') {
          @if (itemPage(part.kind, part.id); as page) {
            <a class="link" [routerLink]="page" [textContent]="part.name"></a>
          } @else {
            <b [textContent]="part.name"></b>
          }

          @if (part.code) {
            <span class="m" [textContent]="' ' + part.code"></span>
          }
        }

        @case ('name') {
          <b [textContent]="part.text"></b>
        }

        @case ('suggested_tag') {
          <span class="tag sug" [textContent]="part.text"></span>
        }

        @case ('accepted_tag') {
          <span class="tag" [textContent]="part.text"></span>
        }
      }
    }
  `,
})
export class Sentence {
  readonly parts = input.required<readonly SentencePart[]>();

  protected readonly itemPage = itemPage;
}
