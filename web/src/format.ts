const inr = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });

export function money(value: number): string {
  return `\u20b9${inr.format(Math.round(value))}`;
}

/** Indian short form: 57,46,000 -> 57.5L, 4,50,00,000 -> 4.5Cr */
export function moneyShort(value: number): string {
  if (value >= 1e7) return `\u20b9${(value / 1e7).toFixed(value >= 1e8 ? 0 : 1)}Cr`;
  if (value >= 1e5) return `\u20b9${(value / 1e5).toFixed(value >= 1e6 ? 0 : 1)}L`;
  if (value >= 1000) return `\u20b9${Math.round(value / 1000)}k`;
  return money(value);
}

export function pct(value: number, digits = 1): string {
  return `${value.toFixed(digits)}%`;
}

export function dateShort(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function dateTimeShort(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function bandTone(band: string): string {
  switch (band) {
    case "Excellent":
    case "Good":
      return "good";
    case "Fair":
      return "fair";
    case "Weak":
      return "weak";
    default:
      return "poor";
  }
}

export function riskTone(band: string): string {
  switch (band) {
    case "Critical":
      return "poor";
    case "High":
      return "weak";
    case "Watch":
      return "fair";
    default:
      return "good";
  }
}

export function stateLabel(state: string): string {
  return state.replace(/_/g, " ");
}
