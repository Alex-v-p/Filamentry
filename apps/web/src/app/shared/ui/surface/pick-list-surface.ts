import { Component, Signal } from '@angular/core';

import { injectSurface } from './open-surface';
import { PickList } from './pick-list';
import { PickListClosing, PickListCreate, PickListState } from './pick-list-types';
import { SurfaceFrame } from './surface-frame';
import { SurfaceOpener, SurfaceRef } from './surface-types';

export interface PickListOptions<Value> {
  /** What is chosen: "Material". Also the title of the sheet on a phone. */
  title: string;

  /** The field it belongs to: the list is as wide, and at least 240. */
  origin: HTMLElement;

  state: Signal<PickListState<Value>>;

  /** The current value; leave it out when there is none. */
  chosen?: Value;

  sameValue?: (a: Value, b: Value) => boolean;

  /** Where it opens when nothing is chosen, or the choice isn't one of the options. */
  startAt?: Value;

  /** Without it there is a search from 8 options on. See `PickList.searchable`. */
  searchable?: boolean;

  /** For a field to type in: it takes over a character, or empty text after erasing. */
  typeInstead?: (typed: string) => void;

  create?: PickListCreate;

  closing?: PickListClosing;

  retry?: () => void;
}

/** Either an option that was there, or the text of a new one. */
export type PickResult<Value> = { picked: Value } | { created: string };

@Component({
  selector: 'app-pick-list-surface',
  imports: [PickList, SurfaceFrame],
  template: `
    <app-surface-frame>
      <app-pick-list
        [class.-mx-3]="surface.form() === 'sheet'"
        [title]="surface.title"
        [state]="surface.data.state()"
        [chosen]="chosen"
        [sameValue]="surface.data.sameValue ?? sameByDefault"
        [searchable]="surface.data.searchable"
        [startAt]="surface.data.startAt"
        [typeInstead]="surface.data.typeInstead"
        [create]="surface.data.create ?? null"
        (picked)="surface.close({ picked: $event })"
        (created)="surface.close({ created: $event })"
        [closing]="surface.data.closing ?? null"
        (retried)="surface.data.retry?.()"
        (closingChosen)="chooseClosing()"
      />
    </app-surface-frame>
  `,
})
class PickListSurface<Value> {
  protected readonly surface = injectSurface<PickListOptions<Value>, PickResult<Value>>();

  protected readonly chosen =
    this.surface.data.chosen === undefined ? [] : [this.surface.data.chosen];

  protected readonly sameByDefault = Object.is;

  protected chooseClosing(): void {
    this.surface.close();
    void this.surface.closed.then(() => this.surface.data.closing?.run());
  }
}

/** Opens a list below its field, or as a sheet on a phone. Undefined means the old value stays. */
export function openPickList<Value>(
  surfaces: SurfaceOpener,
  options: PickListOptions<Value>,
): SurfaceRef<PickResult<Value>> {
  return surfaces.open<PickListSurface<Value>, PickListOptions<Value>, PickResult<Value>>(
    PickListSurface<Value>,
    { kind: 'list', title: options.title, origin: options.origin, data: options },
  );
}
