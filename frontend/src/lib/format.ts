import type { Confidentiality, DocumentStatus } from "@/api/types";

export const CONFIDENTIALITY_LABELS: Record<Confidentiality, string> = {
  public: "Pública",
  internal: "Interna",
  confidential: "Confidencial",
};

export const STATUS_LABELS: Record<DocumentStatus, string> = {
  pending: "En cola",
  processing: "Indexando",
  ready: "Listo",
  failed: "Error",
};

export function plural(count: number, singular: string, pluralForm: string): string {
  return `${count} ${count === 1 ? singular : pluralForm}`;
}

const dateFormat = new Intl.DateTimeFormat("es-AR", {
  day: "2-digit",
  month: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

export function formatDate(iso: string): string {
  return dateFormat.format(new Date(iso));
}

const secondsFormat = new Intl.NumberFormat("es-AR", { maximumFractionDigits: 1 });
const integerFormat = new Intl.NumberFormat("es-AR");

export const formatNumber = (value: number) => integerFormat.format(value);

/** Duración legible: milisegundos si es corta, segundos con un decimal si no. */
export function formatMs(ms: number): string {
  return ms < 1000 ? `${Math.round(ms)} ms` : `${secondsFormat.format(ms / 1000)} s`;
}

/** Ubicación de un fragmento dentro de su documento. */
export function formatPages(start: number | null, end: number | null = null): string | null {
  if (start === null) return null;
  return end !== null && end !== start ? `págs. ${start}-${end}` : `pág. ${start}`;
}
