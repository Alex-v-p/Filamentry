import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ProblemBlock } from '../../shared/ui/feedback/problem-block';
import { PageChrome } from './page-chrome';
import { Viewport } from './viewport';

/** Board P10.8. Also stands in, with other words, for destinations that are not built yet. */
@Component({
  selector: 'app-missing-page',
  imports: [ProblemBlock, RouterLink],
  template: `
    <app-problem-block
      class="panel p-6"
      icon="q"
      [heading]="isNotBuilt() ? 'This page isn’t built yet.' : 'We can’t find this page'"
      [text]="isNotBuilt() ? undefined : 'It may have been deleted, or the link is wrong.'"
      [level]="hasTitleAbove() ? 2 : 1"
    >
      @if (!isLibrary()) {
        <a class="btn pri" routerLink="/">Go to Library</a>
      }

      <!-- Not on a stand-in: Activity is not built either, so it would lead from one to another. -->
      @if (!isNotBuilt()) {
        <a class="btn" routerLink="/activity">Open Activity</a>
      }
    </app-problem-block>
  `,
  host: { class: 'block' },
})
export class MissingPage {
  /** `false` for a destination without a page yet; set from the route data. */
  readonly built = input<boolean | undefined>(true);

  private readonly viewport = inject(Viewport);

  private readonly chrome = inject(PageChrome);

  /** The unknown-address route sets nothing, and the router then passes `undefined`. */
  protected readonly isNotBuilt = computed(() => this.built() === false);

  /** The Library's own stand-in: a button to the Library would do nothing there. */
  protected readonly isLibrary = computed(() => {
    const page = this.chrome.page();

    return this.isNotBuilt() && page?.kind === 'main' && page.destination === 'library';
  });

  protected readonly hasTitleAbove = computed(
    () => this.viewport.isPhone() && !this.chrome.page()?.hideBarTitle,
  );
}
