import { Component, inject } from '@angular/core';

import { Button } from '../../shared/ui/button/button';
import { SurfaceFrame, SurfaceMain, injectSurface } from '../../shared/ui/surface';
import { SHORTCUT_GROUPS } from './shortcuts-list';
import { ShortcutsSetting } from './shortcuts-setting';

/** The content of "Keyboard shortcuts". Content of a `dialog` surface. */
@Component({
  selector: 'app-shortcuts-dialog',
  imports: [Button, SurfaceFrame, SurfaceMain],
  templateUrl: './shortcuts-dialog.html',
})
export class ShortcutsDialog {
  protected readonly groups = SHORTCUT_GROUPS;

  protected readonly setting = inject(ShortcutsSetting);

  protected readonly surface = injectSurface();
}
