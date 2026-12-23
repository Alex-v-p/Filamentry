import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, computed, effect, inject, signal } from '@angular/core';

import { PreferenceStore } from './preference-store';

export type ThemeChoice = 'system' | 'light' | 'dark';

export type Theme = 'light' | 'dark';

function isThemeChoice(value: unknown): value is ThemeChoice {
  return value === 'system' || value === 'light' || value === 'dark';
}

/** Sets `data-theme="light|dark"` on the root element; styles key off that attribute. */
@Injectable({ providedIn: 'root' })
export class ThemeService {
  private readonly preference = inject(PreferenceStore).preference<ThemeChoice>(
    'theme',
    'system',
    isThemeChoice,
  );

  private readonly systemIsDark = signal(false);

  readonly choice = this.preference.value;

  /** What is shown: the choice, or what the device asks for. */
  readonly theme = computed<Theme>(() => {
    const choice = this.choice();

    if (choice !== 'system') {
      return choice;
    }

    return this.systemIsDark() ? 'dark' : 'light';
  });

  constructor() {
    const root = inject(DOCUMENT).documentElement;
    const query = window.matchMedia?.('(prefers-color-scheme: dark)');

    if (query) {
      const follow = () => this.systemIsDark.set(query.matches);

      follow();
      query.addEventListener('change', follow);
      inject(DestroyRef).onDestroy(() => query.removeEventListener('change', follow));
    }

    effect(() => root.setAttribute('data-theme', this.theme()));
  }

  choose(choice: ThemeChoice): void {
    this.preference.set(choice);
  }
}
