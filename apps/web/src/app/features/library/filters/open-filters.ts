/** Opens one filter or all of them, in the form that fits the window. */
import { Injectable, inject } from '@angular/core';

import { Viewport } from '../../../core/shell/viewport';
import { Surfaces } from '../../../shared/ui/surface';
import type { LibraryAddress } from '../data/library-address';
import { FilterId, filterById } from './filter-catalogue';
import { FilterPanel, PanelData } from './filter-panel';
import { FilterPopover, PopoverData } from './filter-popover';

@Injectable({ providedIn: 'root' })
export class OpenFilters {
  private readonly surfaces = inject(Surfaces);

  private readonly viewport = inject(Viewport);

  /** From a chip or a filter in use. On a phone that is the sheet, open at this filter. */
  one(address: LibraryAddress, filter: FilterId | 'fits', origin: HTMLElement): void {
    if (this.viewport.isPhone()) {
      this.all(address, origin, filter);
      return;
    }

    this.surfaces.open(FilterPopover, {
      kind: 'popover',
      title: filter === 'fits' ? 'Fits filament on hand' : filterById(filter).name,
      origin,
      data: { address, filter } satisfies PopoverData,
    });
  }

  all(address: LibraryAddress, origin: HTMLElement, filter: PanelData['filter'] = null): void {
    this.surfaces.open(FilterPanel, {
      // A popover is a sheet on a phone; a drawer would be a full page there.
      kind: this.viewport.isPhone() ? 'popover' : 'drawer',
      title: 'Filters',
      origin,
      data: { address, filter } satisfies PanelData,
    });
  }
}
