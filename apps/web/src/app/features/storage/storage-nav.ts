import { Component } from '@angular/core';
import { RouterLink } from '@angular/router';

import { SETTINGS_SECTIONS } from '../settings/settings-sections';

/** The list beside the settings pages, with this page marked (board F24). */
@Component({
  selector: 'app-storage-nav',
  imports: [RouterLink],
  host: { class: 'block w-52 flex-none' },
  template: `
    <nav class="toc col g2 sticky top-6 pt-1" aria-label="Settings">
      @for (section of sections; track section.id) {
        <a [routerLink]="section.path" [fragment]="section.id">
          <span>{{ section.label }}</span>
        </a>
      }

      <a routerLink="/storage" aria-current="page"><span>Storage and backup</span></a>
    </nav>
  `,
})
export class StorageNav {
  protected readonly sections = SETTINGS_SECTIONS;
}
