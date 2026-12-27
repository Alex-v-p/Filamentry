/**
 * The library before the first model: boards G3 and G74. A way whose page isn't built is left
 * out; with no way left the page only says that the library is empty. "Load demo data" shows as soon
 * as the server says that it can be loaded, and opens the window of D9.
 */
import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Icon } from '../../../shared/ui/icon/icon';
import type { IconName } from '../../../shared/ui/icon/icons';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { DemoData } from '../../settings/demo/demo-data';
import { loadText } from '../../settings/demo/demo-words';
import { openLoadDemo } from '../../settings/demo/load-dialog';
import { libraryLinks } from '../data/library-links';

interface Way {
  icon: IconName;

  title: string;

  text: string;

  action: string;

  link: string | null;

  isFirst?: boolean;
}

/** Read when the page is made: the links are the one place that knows which pages exist. */
function waysToStart(): Way[] {
  const ways: readonly Way[] = [
    {
      icon: 'upload',
      title: 'Upload files',
      text: 'From this device. Your original files are kept as they are.',
      action: 'Choose files',
      link: libraryLinks.addModel,
      isFirst: true,
    },
    {
      icon: 'link',
      title: 'Save a link',
      text: 'For a model you found online and want to look at later. Nothing is downloaded.',
      action: 'Add link',
      link: libraryLinks.saveLink,
    },
    {
      icon: 'folder',
      title: 'Watch a folder',
      text: 'New files in it are offered here by themselves. Filamentry only reads the folder.',
      action: 'Add folder',
      link: libraryLinks.watchFolder,
    },
  ];

  return ways.filter((way) => way.link);
}

@Component({
  selector: 'app-first-use',
  imports: [Icon, RouterLink],
  host: { class: 'col g32 mx-auto max-w-[800px] pt-6 pb-10' },
  template: `
    <div class="col g8">
      @if (viewport.isPhone()) {
        <h2 class="display">{{ title }}</h2>
      } @else {
        <h1 class="display" data-page-title>{{ title }}</h1>
      }

      <p class="m">{{ ways.length > 0 ? 'Pick a way to start.' : 'Your library is empty.' }}</p>
    </div>

    @if (ways.length > 0) {
      <ul class="panel px-4 py-1 sm:px-6">
        @for (way of ways; track way.title; let first = $first) {
          <li class="row g16 wrap py-4" [class.border-t]="!first" [class.border-line]="!first">
            <app-icon [name]="way.icon" [size]="24" />

            <span class="grow basis-48">
              <span class="b block">{{ way.title }}</span>
              <span class="s m block">{{ way.text }}</span>
            </span>

            @if (isOffline()) {
              <button type="button" class="btn" disabled>{{ way.action }}</button>
            } @else {
              <a class="btn" [class.pri]="way.isFirst" [routerLink]="way.link">{{ way.action }}</a>
            }
          </li>
        }

        @if (demoText(); as text) {
          <li class="row g16 wrap border-t border-line py-4">
            <app-icon name="lib" [size]="24" />

            <span class="grow basis-48">
              <span class="b block">Load demo data</span>
              <span class="s m block">{{ text }}</span>
            </span>

            <button type="button" class="btn" [disabled]="isOffline()" (click)="loadDemo()">
              {{ demo.isBusy() ? 'Show progress' : 'Load' }}
            </button>
          </li>
        }
      </ul>

      <p class="s m">You don’t need a printer or AI for any of this.</p>
    }
  `,
})
export class FirstUse {
  protected readonly ways = waysToStart();

  protected readonly title = this.ways.length > 0 ? 'Add your first model' : 'No models yet';

  protected readonly viewport = inject(Viewport);

  private readonly connection = inject(Connection);

  protected readonly isOffline = computed(() => this.connection.isOffline());

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  protected readonly demo = inject(DemoData);

  protected readonly demoText = computed(() => {
    const demo = this.demo.demo();

    return demo && demo.state !== 'loaded' ? loadText(demo) : null;
  });

  constructor() {
    void this.demo.read().then((demo) => {
      // The setup page was closed while it was loading: this is where that is seen (F23.20).
      if (demo?.state === 'loading') {
        this.loadDemo();
      }
    });
  }

  protected loadDemo(): void {
    void openLoadDemo(this.surfaces, this.toasts, this.demo);
  }
}
