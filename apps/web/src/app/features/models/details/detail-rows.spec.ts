import { describe, expect, it } from 'vitest';

import type { MaterialView } from '../data/model-types';
import { materialNote, materialText, otherNamesText } from './detail-rows';

function material(change: Partial<MaterialView> = {}): MaterialView {
  return {
    filaments: [{ material: 'PETG', colour_name: 'black', colour_hex: null }],
    origin: 'print_of_model',
    revision_label: 'r1',
    print_failed: false,
    ...change,
  } as MaterialView;
}

describe('the material of a revision', () => {
  it('names the revision a material comes from', () => {
    expect(materialNote(material())).toContain('r1');
    expect(materialNote(material({ print_failed: true }))).toContain('failed');
    expect(materialNote(material({ origin: 'slicer' }))).toBeNull();
  });

  it('is nothing when no material is known', () => {
    expect(materialText(null)).toBeNull();
    expect(materialText(material({ filaments: [] }))).toBeNull();
  });

  it('folds other names after three', () => {
    expect(otherNamesText(['a', 'b', 'c', 'd'], false)).toBe('a, b, c and 1 more');
    expect(otherNamesText(['a', 'b', 'c', 'd'], true)).toBe('a, b, c, d');
  });
});
