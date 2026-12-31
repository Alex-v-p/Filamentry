/** Favourites or Recently opened with nothing in it: boards G52.1 and G52.2. */
import { Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../../../shared/ui/icon/icon';
import { libraryLinks } from '../data/library-links';

const WORDS = {
  favourites: {
    icon: 'star',
    heading: 'No favourites yet',
    text: 'Click the star on a model to keep it here. On a phone, open the model and tap the star.',
  },
  recent: {
    icon: 'history',
    heading: 'Nothing opened yet',
    text: 'The last 30 models you open show up here, newest first.',
  },
} as const;

@Component({
  selector: 'app-empty-list',
  imports: [Icon, RouterLink],
  host: { class: 'col g12 items-start' },
  template: `
    <app-icon [name]="words().icon" [size]="26" />

    <p class="b">{{ words().heading }}</p>

    <p class="s m">{{ words().text }}</p>

    <a class="btn sm" [routerLink]="allModels">Show all models</a>
  `,
})
export class EmptyList {
  readonly list = input.required<'favourites' | 'recent'>();

  protected readonly words = computed(() => WORDS[this.list()]);

  protected readonly allModels = libraryLinks.allModels;
}
