export interface LimitValues {
  waiting: string;
  timeout: string;
  dropAfter: string;
}

export const LIMITS = {
  waiting: { label: 'Maximum waiting jobs', min: 1, max: 1_000, unit: '' },
  timeout: { label: 'Give up after', min: 5, max: 240, unit: ' s' },
  dropAfter: { label: 'Drop after', min: 1, max: 168, unit: ' h' },
} satisfies Record<keyof LimitValues, { label: string; min: number; max: number; unit: string }>;

export function limitError(field: keyof LimitValues, typed: string): string | null {
  if (!typed.trim()) {
    return null;
  }

  const { min, max, unit } = LIMITS[field];
  const value = Number(typed);

  return /^\d+$/.test(typed.trim()) && value >= min && value <= max
    ? null
    : `Enter ${min} to ${max}${unit}.`;
}
