/**
 * What a typed text means. `value: null` without a problem is an empty field: unknown, never 0.
 * With a problem the text has no usable value.
 */
export interface Parsed<Value> {
  value: Value | null;
  problem: string | null;
}

export function parsedValue<Value>(value: Value | null): Parsed<Value> {
  return { value, problem: null };
}

export function parsedProblem<Value>(problem: string): Parsed<Value> {
  return { value: null, problem };
}
