import { Component, signal } from '@angular/core';

import { AlertsBell } from '../../core/shell/alerts-bell';
import { BottomTabs } from '../../core/shell/bottom-tabs';
import { Header } from '../../core/shell/header';
import { HeaderMenu } from '../../core/shell/header-menu';
import { MissingPage } from '../../core/shell/missing-page';
import { PageBanner } from '../../core/shell/page-banner';
import { PageProblem } from '../../core/shell/page-problem';
import { PhoneTopBar } from '../../core/shell/phone-top-bar';
import { PlanOutdated } from '../../core/shell/plan-outdated';
import { printerStatus } from '../../core/shell/printer-status';
import { BACKGROUND_JOBS } from '../../core/shell/shell-sources';
import { ShortcutsDialog } from '../../core/shell/shortcuts-dialog';
import { Icon } from '../../shared/ui/icon/icon';
import {
  LIBRARY_BAR,
  LOADED_AT,
  MODEL_BAR,
  NOW,
  PRINTING_STATUS,
  STATUS_EXAMPLES,
} from './shell-patterns-data';

/** Every state of the shared shell pieces, to compare with the design boards. Development only. */
@Component({
  selector: 'app-shell-patterns',
  imports: [
    AlertsBell,
    BottomTabs,
    Header,
    HeaderMenu,
    Icon,
    MissingPage,
    PageBanner,
    PageProblem,
    PhoneTopBar,
    PlanOutdated,
    ShortcutsDialog,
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
  protected readonly printing = PRINTING_STATUS;

  protected readonly statuses = STATUS_EXAMPLES.map((example) => ({
    ...example,
    status: printerStatus(example.input),
  }));

  protected readonly libraryBar = LIBRARY_BAR;

  protected readonly modelBar = MODEL_BAR;

  protected readonly loadedAt = LOADED_AT;

  protected readonly now = NOW;
}
