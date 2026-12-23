import { Component, inject } from '@angular/core';
import { RouterOutlet } from '@angular/router';

import { NavigationMemory } from '../../core/shell/navigation-memory';

/**
 * Around the pattern pages, which lie outside the shell: a page opened from another one starts at
 * the top, and Back and Forward return to the old place, as inside the app.
 */
@Component({
  selector: 'app-patterns-frame',
  imports: [RouterOutlet],
  template: `<router-outlet />`,
})
export class PatternsFrame {
  constructor() {
    inject(NavigationMemory).start();
  }
}
