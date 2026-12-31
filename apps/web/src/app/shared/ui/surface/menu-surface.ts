import { Component } from '@angular/core';

import { Menu } from './menu';
import { MenuEntry } from './menu-types';
import { injectSurface } from './open-surface';
import { SurfaceFrame } from './surface-frame';
import { SurfaceOpener, SurfaceRef } from './surface-types';

export interface MenuOptions {
  /** "More for Split Ethernet sleeve": read out, and the title of the sheet on a phone. */
  title: string;

  /** The title of the sheet on a phone, when it isn't `title`: the name of the item. */
  heading?: string;

  origin: HTMLElement;
  entries: readonly MenuEntry[];

  /** Pixels; the default is 260, or 300 when one of its steps has fields. */
  width?: number;
}

/** A step with fields needs more room, also from the menu's first list, so that it doesn't jump. */
const WIDTH_WITH_FIELDS = 300;

@Component({
  selector: 'app-menu-surface',
  imports: [Menu, SurfaceFrame],
  template: `
    <app-surface-frame [heading]="surface.heading">
      <app-menu [title]="surface.title" [entries]="surface.data" />
    </app-surface-frame>
  `,
})
class MenuSurface {
  protected readonly surface = injectSurface<readonly MenuEntry[]>();
}

function hasFields(entries: readonly MenuEntry[]): boolean {
  return entries.some(
    (entry) =>
      typeof entry === 'object' && 'step' in entry && !!entry.step && 'content' in entry.step,
  );
}

/** Opens a menu below its button, or as a sheet on a phone. */
export function openMenu(surfaces: SurfaceOpener, options: MenuOptions): SurfaceRef<void> {
  return surfaces.open(MenuSurface, {
    kind: 'menu',
    title: options.title,
    heading: options.heading,
    origin: options.origin,
    data: options.entries,
    width: options.width ?? (hasFields(options.entries) ? WIDTH_WITH_FIELDS : undefined),
  });
}
