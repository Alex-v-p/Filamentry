import { Component, signal } from '@angular/core';

import { AlertsBell } from '../../core/shell/alerts-bell';
import { BottomTabs } from '../../core/shell/bottom-tabs';
import { Header } from '../../core/shell/header';
import { DEMO_STRIP_TEXTS } from '../../core/shell/demo-strip';
import { HeaderMenu } from '../../core/shell/header-menu';
import { MissingPage } from '../../core/shell/missing-page';
import { PhoneTopBar } from '../../core/shell/phone-top-bar';
import { PlanOutdated } from '../../core/shell/plan-outdated';
import { printerStatus } from '../../core/shell/printer-status';
import { ShellBanner } from '../../core/shell/shell-banner';
import { BACKGROUND_JOBS } from '../../core/shell/shell-sources';
import { ShortcutsDialog } from '../../core/shell/shortcuts-dialog';
import { ProblemBlock } from '../../shared/ui/feedback/problem-block';
import { Icon } from '../../shared/ui/icon/icon';
import {
  LIBRARY_BAR,
  LOADED_AT,
  MODEL_BAR,
  NOW,
  PRINTING_STATUS,
  STATUS_EXAMPLES,
} from './shell-patterns-data';
import { SurfacePreview, previewOf } from './surface-preview';

/** Every state of the shared shell pieces, to compare with the design boards. Development only. */
@Component({
  selector: 'app-shell-patterns',
  imports: [
    AlertsBell,
    BottomTabs,
    Header,
    Icon,
    MissingPage,
    PhoneTopBar,
    PlanOutdated,
    ProblemBlock,
    ShellBanner,
    SurfacePreview,
  ],
  templateUrl: './shell-patterns.html',
  providers: [
    {
      // Board P9.10: the menu while files are being read.
      provide: BACKGROUND_JOBS,
      useValue: {
        running: signal([
          { label: 'Reading files', percent: 62, path: '/folders', pageName: 'Folders' },
        ]),
      },
    },
  ],
})
export class ShellPatterns {
  protected readonly headerMenu = previewOf((surfaces) =>
    surfaces.open(HeaderMenu, { kind: 'menu', title: 'More' }),
  );

  protected readonly shortcuts = previewOf((surfaces) =>
    surfaces.open(ShortcutsDialog, { kind: 'dialog', title: 'Keyboard shortcuts' }),
  );

  protected readonly printing = PRINTING_STATUS;

  protected readonly statuses = STATUS_EXAMPLES.map((example) => ({
    ...example,
    status: printerStatus(example.input),
  }));

  protected readonly demoTexts = Object.values(DEMO_STRIP_TEXTS);

  protected readonly libraryBar = LIBRARY_BAR;

  protected readonly modelBar = MODEL_BAR;

  protected readonly loadedAt = LOADED_AT;

  protected readonly now = NOW;
}
