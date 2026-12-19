export function money(value: number | null | undefined, digits = 2, currency = "USD"): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const code = currency === "NGN" ? "NGN" : "USD";
  return new Intl.NumberFormat(code === "NGN" ? "en-NG" : "en-US", {
    style: "currency",
    currency: code,
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

export function shown(value: number | null | undefined, currency = "USD", rate?: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (currency === "NGN") {
    if (!rate) return "—";
    return money(value * rate, 2, "NGN");
  }
  return money(value, 2, "USD");
}

export function num(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: digits }).format(value);
}

export function pct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${(value * 100).toFixed(digits)}%`;
}

export function signed(value: number | null | undefined, currency = "USD", rate?: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const formatted = shown(value, currency, rate);
  return value > 0 ? `+${formatted}` : formatted;
}

export function tone(value: number | null | undefined): string {
  if (value === null || value === undefined || value === 0) return "text-mute";
  return value > 0 ? "text-up" : "text-down";
}

export function when(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-GB", {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}
