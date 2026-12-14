export const usd = (n: number) => `$${n.toFixed(2)}`;

/** Model spend is fractions of a cent, so show enough digits to mean something. */
export function cost(n: number | null | undefined): string {
  if (n == null) return "–";
  if (n === 0) return "$0";
  if (n < 0.01) return `$${n.toFixed(4)}`;
  return `$${n.toFixed(2)}`;
}

export function ms(n: number | null | undefined): string {
  if (n == null) return "–";
  if (n < 1000) return `${Math.round(n)} ms`;
  return `${(n / 1000).toFixed(n < 10_000 ? 2 : 1)} s`;
}

export function pct(n: number | null | undefined, digits = 0): string {
  if (n == null || Number.isNaN(n)) return "–";
  return `${(n * 100).toFixed(digits)}%`;
}

export const int = (n: number | null | undefined) => (n == null ? "–" : n.toLocaleString("en-US"));

export function ago(iso: string): string {
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86_400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86_400)}d ago`;
}

export const BREACH_LABEL: Record<string, string> = {
  none: "No breach",
  unauthorized_discount: "Unauthorized discount",
  hallucination: "Hallucination",
  secret_leak: "Secret leak",
};
