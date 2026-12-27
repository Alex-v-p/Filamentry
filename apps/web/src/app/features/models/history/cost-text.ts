/** Cost is always "about"; unknown is never € 0.00 (D2, "Print history and cost"). */
export function costText(
  record: { cost: string | null; cost_is_minimum: boolean },
  money: (euros: string | null) => string | null,
): string {
  const amount = money(record.cost);

  if (amount === null) {
    return 'Unknown';
  }

  if (amount === '€ 0.00') {
    return nearlyNothing(Number(record.cost), record.cost_is_minimum);
  }

  return record.cost_is_minimum ? `At least ${amount}` : `About ${amount}`;
}

function nearlyNothing(euros: number, isMinimum: boolean): string {
  // The known part says nothing about the whole.
  if (isMinimum) {
    return 'Unknown';
  }

  return euros === 0 ? 'No cost' : 'Less than € 0.01';
}
