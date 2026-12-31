/** The address of a collection or saved search that was deleted: board G65.9. */
import { Component, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ProblemBlock } from '../../../shared/ui/feedback';
import { libraryLinks } from '../data/library-links';

@Component({
  selector: 'app-list-gone',
  imports: [ProblemBlock, RouterLink],
  host: { class: 'block' },
  template: `
    <app-problem-block
      icon="q"
      [heading]="'This ' + what() + ' doesn’t exist any more'"
      text="It was deleted. Its models are still in your library."
    >
      <a class="btn" [routerLink]="links.allModels">Show all models</a>
    </app-problem-block>
  `,
})
export class ListGone {
  readonly what = input.required<'collection' | 'saved search'>();

  protected readonly links = libraryLinks;
}
