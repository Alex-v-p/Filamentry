/** Which components are shown and marked. No three.js. */

import type { MeshComponent } from './viewer-types';

export type NamedComponent = Pick<MeshComponent, 'id' | 'name' | 'objectKey' | 'plate'>;

export class ComponentState {
  private readonly hidden = new Set<string>();

  private marked: string | null = null;

  private components: readonly NamedComponent[] = [];

  get highlighted(): string | null {
    return this.marked;
  }

  replace(components: readonly NamedComponent[]): void {
    this.components = components;
    this.hidden.clear();
    this.marked = null;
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

  highlight(id: string | null): void {
    this.marked = id !== null && this.has(id) ? id : null;
  }

  list(): MeshComponent[] {
    return this.components.map(({ id, name, objectKey, plate }) => ({
      id,
      name,
      objectKey,
      plate,
      visible: !this.hidden.has(id),
      highlighted: this.marked === id,
    }));
  }

  private has(id: string): boolean {
    return this.components.some((component) => component.id === id);
  }
}
