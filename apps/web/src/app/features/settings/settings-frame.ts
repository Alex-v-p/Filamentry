import { Component, computed, inject, input, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, RouterLink } from '@angular/router';

import { PageChrome } from '../../core/shell/page-chrome';
import { Viewport } from '../../core/shell/viewport';
import { SETTINGS_SECTIONS } from './settings-sections';

/**
 * The frame of every settings page: the list of sections beside it from 900 px (D9, "Side list"),
 * and on a phone the page's own title with a way back to the list.
 */
@Component({
  selector: 'app-settings-frame',
  imports: [RouterLink],
  host: { class: 'block', '(window:scroll)': 'markNearestSection()' },
  template: `
    <div class="flex items-start gap-16">
      @if (!viewport.isPhone()) {
        <nav class="toc col g2 sticky top-6 w-52 flex-none pt-1" aria-label="Settings">
          @for (section of sections; track section.id) {
            <a
              [routerLink]="section.path"
              [fragment]="section.id"
              [attr.aria-current]="section.id === current() ? 'page' : null"
              (click)="marked.set(section.id)"
            >
              <span>{{ section.label }}</span>
            </a>
          }

          <a routerLink="/storage"><span>Storage and backup</span></a>
        </nav>
      }

      <div class="w-full max-w-200 min-w-0">
        @if (!viewport.isPhone()) {
          <h1 class="t1 mb-8" data-page-title>Settings</h1>
        }

        <div class="col g48">
          <ng-content />
        </div>
      </div>
    </div>
  `,
})
export class SettingsFrame {
  /** The title of this page in the phone's bar. */
  readonly phoneTitle = input.required<string>();

  /** The section this page starts with. */
  readonly first = input.required<string>();

  protected readonly viewport = inject(Viewport);

  protected readonly sections = SETTINGS_SECTIONS;

  protected readonly marked = signal<string | null>(null);

  private readonly fragment = toSignal(inject(ActivatedRoute).fragment);

  protected readonly current = computed(() => this.marked() ?? this.fragment() ?? this.first());

  constructor() {
    const viewport = this.viewport;

    inject(PageChrome).describe(() =>
      viewport.isPhone() ? { title: this.phoneTitle(), up: '/settings' } : {},
    );
  }

  /** The section nearest the top while scrolling. */
  protected markNearestSection(): void {
    const nearest = this.sections
      .map(({ id }) => ({ id, element: document.getElementById(id) }))
      .filter(({ element }) => element !== null)
      .map(({ id, element }) => ({ id, top: element!.getBoundingClientRect().top }))
      .sort((first, second) => Math.abs(first.top) - Math.abs(second.top))[0];

    this.marked.set(nearest?.id ?? null);
  }
}
