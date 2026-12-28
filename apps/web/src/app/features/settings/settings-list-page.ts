import { Component, computed, effect, inject } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { AiState } from '../../core/ai/ai-state';
import { ApiClient } from '../../core/api/api-client';
import { SessionStore } from '../../core/auth/session-store';
import { createResource } from '../../core/data/resource';
import { formatTime } from '../../core/format/instant';
import { ThemeService } from '../../core/preferences/theme';
import { Viewport } from '../../core/shell/viewport';
import {
  THEME_LINES,
  filamentLine,
  hoursLine,
  passwordLine,
  printerLine,
} from '../../core/status/short-lines';
import { Icon } from '../../shared/ui/icon/icon';
import { alertsLine, foldersLine } from './general/summaries';
import { SETTINGS_SECTIONS } from './settings-sections';

/** The list of sections on a phone (F28). A line that isn't known yet stays out. */
@Component({
  selector: 'app-settings-list-page',
  imports: [Icon, RouterLink],
  host: { class: 'block' },
  template: `
    <ul class="panel px-4">
      @for (section of sections; track section.id) {
        <li [class]="$first ? '' : 'border-t border-line'">
          <a class="row g16 min-h-16 py-2.5" [routerLink]="section.path" [fragment]="section.id">
            <app-icon [name]="section.icon" />

            <span class="grow">
              <span class="b">{{ section.label }}</span>

              @if (lines()[section.id]; as line) {
                <br />
                <span class="s m">{{ line }}</span>
              }
            </span>

            <app-icon name="right" />
          </a>
        </li>
      }

      <li class="border-t border-line">
        <a class="row g16 min-h-16 py-2.5" routerLink="/storage">
          <app-icon name="drive" />

          <span class="b grow">Storage and backup</span>

          <app-icon name="right" />
        </a>
      </li>
    </ul>
  `,
})
export class SettingsListPage {
  private readonly api = inject(ApiClient);

  private readonly session = inject(SessionStore);

  private readonly theme = inject(ThemeService);

  protected readonly sections = SETTINGS_SECTIONS;

  private readonly settings = createResource({
    params: () => 'list-settings',
    load: () => this.api.get('/api/v1/planner/settings'),
  });

  private readonly demo = createResource({
    params: () => 'list-demo',
    load: () => this.api.get('/api/v1/printer/demo-state'),
  });

  private readonly printer = createResource({
    params: () => 'list-printer',
    load: () => this.api.get('/api/v1/printer/status'),
  });

  private readonly folders = createResource({
    params: () => 'list-folders',
    load: () => this.api.get('/api/v1/imports/folders'),
  });

  private readonly watched = createResource({
    params: () => 'list-alerts',
    load: () => this.api.get('/api/v1/inbox/watched'),
  });

  private readonly ai = inject(AiState).settings;

  protected readonly lines = computed<Record<string, string>>(() => {
    const settings = this.settings.data();
    const demo = this.demo.data();
    const folders = this.folders.data();
    const watched = this.watched.data();
    const ai = this.ai.data();
    const session = this.session.session();
    const pausedUntil = formatTime(this.printer.data()?.watching_paused_until);

    return {
      hours: settings ? hoursLine(settings) : '',
      filament: settings ? filamentLine(settings) : '',
      printer: demo ? printerLine(demo.printer_source, pausedUntil) : '',
      folders: folders ? foldersLine(folders) : '',
      alerts: watched ? alertsLine(watched) : '',
      ai: ai
        ? ai.node.state === 'not_configured'
          ? 'Not set up'
          : ai.node.state === 'unreachable'
            ? 'AI doesn’t answer'
            : ai.ai_on
              ? 'On'
              : 'Off'
        : '',
      appearance: THEME_LINES[this.theme.choice()],
      demo: demo ? (demo.demo_data_loaded ? 'In use' : 'Not loaded') : '',
      password: passwordLine(session?.auth_enabled, session?.other_sessions),
    };
  });

  constructor() {
    const viewport = inject(Viewport);
    const router = inject(Router);

    // From 900 px there is no list, also when the window grows while it is open.
    effect(() => {
      if (!viewport.isPhone()) {
        void router.navigateByUrl('/settings/planning', { replaceUrl: true });
      }
    });
  }
}
