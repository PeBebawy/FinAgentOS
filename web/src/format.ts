/** Presentation-only formatting of canonical decimal strings from the API. */

const MINUS = "−";

function group(integer: string): string {
  return integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

export function formatMoney(
  value: string | null | undefined,
  currency?: string,
  exponent = 2,
  options: { signed?: boolean } = {},
): string {
  if (value === null || value === undefined || value === "") return "—";
  const negative = value.startsWith("-");
  const body = negative ? value.slice(1) : value;
  const [rawInt = "0", rawFrac = ""] = body.split(".");
  const fraction = exponent > 0 ? rawFrac.padEnd(exponent, "0").slice(0, exponent) : "";
  const integer = group(rawInt);
  const sign = negative ? MINUS : options.signed && value !== "0" ? "+" : "";
  const amount = exponent > 0 ? `${integer}.${fraction}` : integer;
  return currency ? `${currency} ${sign}${amount}` : `${sign}${amount}`;
}

export function formatRatioPercent(value: string | null | undefined, digits = 2): string {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return `${(number * 100).toFixed(digits).replace("-", MINUS)}%`;
}

export function formatPctPoints(value: string | null | undefined, digits = 2): string {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value) * 100;
  if (!Number.isFinite(number)) return "—";
  const sign = number > 0 ? "+" : number < 0 ? MINUS : "";
  return `${sign}${Math.abs(number).toFixed(digits)} pp`;
}

export function formatDecimal(value: string | null | undefined, digits = 4): string {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return number.toLocaleString("en-GB", {
    minimumFractionDigits: 0,
    maximumFractionDigits: digits,
  });
}

export function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined) return "unavailable";
  return value.toLocaleString("en-GB");
}

/** Presentation-only chart conversion. Never used for an authoritative output. */
export function toChartNumber(value: string | null | undefined): number | null {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

export function periodLabel(period: string | null | undefined): string {
  if (!period) return "—";
  const match = /^(\d{4})-(\d{2})$/.exec(period);
  if (!match) return period;
  const months = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
  ];
  const index = Number(match[2]) - 1;
  return `${months[index] ?? match[2]} ${match[1]}`;
}

export function shortDigest(value: string | null | undefined, size = 12): string {
  if (!value) return "—";
  return value.length > size ? `${value.slice(0, size)}…` : value;
}

export function labelToken(value: string | null | undefined): string {
  return value ? value.replace(/_/g, " ") : "—";
}

export function classNames(...values: (string | false | null | undefined)[]): string {
  return values.filter(Boolean).join(" ");
}

export const STATUS_TONE: Record<string, string> = {
  verified: "border-emerald-400/40 bg-emerald-400/10 text-emerald-300",
  favourable: "border-emerald-400/40 bg-emerald-400/10 text-emerald-300",
  human_annotated: "border-sky-400/40 bg-sky-400/10 text-sky-300",
  unsupported: "border-amber-400/40 bg-amber-400/10 text-amber-300",
  unfavourable: "border-rose-400/40 bg-rose-400/10 text-rose-300",
  unverifiable: "border-slate-400/40 bg-slate-400/10 text-slate-300",
  rejected: "border-rose-400/40 bg-rose-400/10 text-rose-300",
  neutral: "border-slate-400/40 bg-slate-400/10 text-slate-300",
  answer: "border-emerald-400/40 bg-emerald-400/10 text-emerald-300",
  partial_answer: "border-amber-400/40 bg-amber-400/10 text-amber-300",
  clarification_required: "border-sky-400/40 bg-sky-400/10 text-sky-300",
  unsupported_request: "border-amber-400/40 bg-amber-400/10 text-amber-300",
  unavailable_value: "border-slate-400/40 bg-slate-400/10 text-slate-300",
  resource_exhausted: "border-rose-400/40 bg-rose-400/10 text-rose-300",
  provider_failure: "border-rose-400/40 bg-rose-400/10 text-rose-300",
};
