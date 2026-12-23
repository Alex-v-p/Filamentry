import { Component, inject } from '@angular/core';

import { SHORTCUT_GROUPS } from './shortcuts-list';
import { ShortcutsSetting } from './shortcuts-setting';
import { SurfaceHost } from './surface-host';

/** The content of "Keyboard shortcuts". The surface around it draws the title. */
@Component({
  selector: 'app-shortcuts-dialog',
  templateUrl: './shortcuts-dialog.html',
  host: { class: 'flex flex-col gap-[18px]' },
})
export class ShortcutsDialog {
  protected readonly groups = SHORTCUT_GROUPS;

  protected readonly setting = inject(ShortcutsSetting);

  protected readonly surfaces = inject(SurfaceHost);
}
