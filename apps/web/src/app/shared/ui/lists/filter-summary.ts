/** What an applied filter shows: `"PETG"`, `"PETG, PLA"`, and from three `"Material, 3"`. */
export function filterSummary(label: string, values: readonly string[]): string {
  if (values.length === 0) {
    return label;
  }

  return values.length < 3 ? values.join(', ') : `${label}, ${values.length}`;
}
