/** Cost is always "about"; unknown is never € 0.00 (D2, "Print history and cost"). */
export function costText(
  record: { cost: string | null; cost_is_minimum: boolean },
  money: (euros: string | null) => string | null,
): string {
  const amount = money(record.cost);

  if (amount === null) {
    return 'Unknown';
  }

  if (record.cost_is_minimum) {
    return `At least ${amount}`;
  }

  return amount === '€ 0.00' ? 'Less than € 0.01' : `About ${amount}`;
}
