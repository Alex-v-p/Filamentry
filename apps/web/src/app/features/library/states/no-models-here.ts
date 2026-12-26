/** Only archived models are left: the empty grid (D1, "First use"). */
import { Component } from '@angular/core';
import { RouterLink } from '@angular/router';

import { libraryLinks } from '../data/library-links';

@Component({
  selector: 'app-no-models-here',
  imports: [RouterLink],
  host: { class: 'col g12 items-start' },
  template: `
    <p class="b">No models here</p>

    <div class="row g8 wrap">
      <a class="btn" [routerLink]="links.archive">Open the archive</a>

      @if (links.addModel) {
        <a class="btn pri" [routerLink]="links.addModel">Add model</a>
      }
    </div>
  `,
})
export class NoModelsHere {
  protected readonly links = libraryLinks;
}
