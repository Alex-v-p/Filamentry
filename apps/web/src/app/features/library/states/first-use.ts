/**
 * The library before the first model: boards G3 and G74. A way whose page isn't built is left
 * out, and "Load demo data" waits for its window (D9).
 */
import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Icon } from '../../../shared/ui/icon/icon';
import type { IconName } from '../../../shared/ui/icon/icons';
import { libraryLinks } from '../data/library-links';

interface Way {
  icon: IconName;

  title: string;

  text: string;

  action: string;

  link: string | null;

  isFirst?: boolean;
}

const WAYS: readonly Way[] = [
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

@Component({
  selector: 'app-first-use',
  imports: [Icon, RouterLink],
  host: { class: 'col g32 mx-auto max-w-[800px] pt-6 pb-10' },
  template: `
    <div class="col g8">
      @if (viewport.isPhone()) {
        <h2 class="display">Add your first model</h2>
      } @else {
        <h1 class="display" data-page-title>Add your first model</h1>
      }

      @if (ways.length > 0) {
        <p class="m">Pick a way to start.</p>
      }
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
      </ul>
    }

    @if (ways.length > 0) {
      <p class="s m">You don’t need a printer or AI for any of this.</p>
    }
  `,
})
export class FirstUse {
  protected readonly ways = WAYS.filter((way) => way.link);

  protected readonly viewport = inject(Viewport);

  private readonly connection = inject(Connection);

  protected readonly isOffline = computed(() => this.connection.isOffline());
}
