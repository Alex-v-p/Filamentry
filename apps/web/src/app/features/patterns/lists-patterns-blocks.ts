/** Boards A0 and A0b: spool, dots, chips and tags, status, how sure, the four list states. */
import { Component } from '@angular/core';

import { EmptyState } from '../../shared/ui/feedback/empty-state';
import { SkeletonText } from '../../shared/ui/feedback/skeletons';
import { Status } from '../../shared/ui/feedback/status';
import { FilamentDot } from '../../shared/ui/filament/filament-dot';
import { SpoolLine } from '../../shared/ui/filament/spool-line';
import { Icon } from '../../shared/ui/icon/icon';
import { FilterChip } from '../../shared/ui/lists/filter-chip';
import { TagList } from '../../shared/ui/lists/tag-list';
import { ToggleChip } from '../../shared/ui/lists/toggle-chip';
import { Hatch } from '../../shared/ui/numbers/hatch';

@Component({
  selector: 'app-lists-patterns-blocks',
  imports: [
    EmptyState,
    FilamentDot,
    FilterChip,
    Hatch,
    Icon,
    SkeletonText,
    SpoolLine,
    Status,
    TagList,
    ToggleChip,
  ],
  templateUrl: './lists-patterns-blocks.html',
  host: { class: 'col g32' },
})
export class ListsPatternsBlocks {
  protected readonly colours = [
    { name: 'Black', hex: '#2A2D2B' },
    { name: 'White', hex: '#F7F7F4' },
    { name: 'Orange', hex: '#E0682A' },
    { name: 'Sage', hex: '#93AD8C' },
    { name: 'Blue', hex: '#34699F' },
    { name: 'Red', hex: '#C2362C' },
  ];
}
