import { Component, inject } from '@angular/core';

import { ThemeService } from '../../core/preferences/theme';
import { ListsPatternsBlocks } from './lists-patterns-blocks';
import { ListsPatternsDemo } from './lists-patterns-demo';
import { ListsPatternsLists } from './lists-patterns-lists';
import { ListsPatternsLoading } from './lists-patterns-loading';
import { ListsPatternsMessages } from './lists-patterns-messages';
import { ListsPatternsNumbers } from './lists-patterns-numbers';

/** Every state of the shared lists pieces, to compare with the design boards. Development only. */
@Component({
  selector: 'app-lists-patterns',
  imports: [
    ListsPatternsBlocks,
    ListsPatternsDemo,
    ListsPatternsLists,
    ListsPatternsLoading,
    ListsPatternsMessages,
    ListsPatternsNumbers,
  ],
  template: `
    <main class="page col g48 max-md:px-4">
      <header class="row sp wrap">
        <h1 class="t1">Patterns: lists</h1>

        <!-- Board P16 is the same page in dark. -->
        <button
          type="button"
          class="btn sm"
          (click)="theme.choose(theme.theme() === 'dark' ? 'light' : 'dark')"
        >
          {{ theme.theme() === 'dark' ? 'Show light' : 'Show dark' }}
        </button>
      </header>

      <app-lists-patterns-blocks />
      <app-lists-patterns-messages />
      <app-lists-patterns-loading />
      <app-lists-patterns-numbers />
      <app-lists-patterns-demo />
      <app-lists-patterns-lists />
    </main>
  `,
})
export class ListsPatterns {
  protected readonly theme = inject(ThemeService);
}
