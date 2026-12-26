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
