/** Which components are shown and marked. No three.js. */

import type { MeshComponent } from './viewer-types';

export type NamedComponent = Pick<MeshComponent, 'id' | 'name' | 'objectKey' | 'plate'>;

export class ComponentState {
  private readonly hidden = new Set<string>();

  private readonly marked = new Set<string>();

  private components: readonly NamedComponent[] = [];

  get highlighted(): readonly string[] {
    return [...this.marked];
  }

  replace(components: readonly NamedComponent[]): void {
    this.components = components;
    this.hidden.clear();
    this.marked.clear();
  }

  setVisible(id: string, visible: boolean): void {
    if (visible) {
      this.hidden.delete(id);
    } else if (this.has(id)) {
      this.hidden.add(id);
    }
  }

  showAll(): void {
    this.hidden.clear();
  }

  /** Marks these and no others. */
  highlight(ids: readonly string[]): void {
    this.marked.clear();
    ids.filter((id) => this.has(id)).forEach((id) => this.marked.add(id));
  }

  list(): MeshComponent[] {
    return this.components.map(({ id, name, objectKey, plate }) => ({
      id,
      name,
      objectKey,
      plate,
      visible: !this.hidden.has(id),
      highlighted: this.marked.has(id),
    }));
  }

  private has(id: string): boolean {
    return this.components.some((component) => component.id === id);
  }
}
