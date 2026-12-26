import type { KbDocument } from "@/api/types";

const REVOKE_MS = 60_000;

/** Tipo con el que el navegador puede mostrar el archivo, o `null` si solo se puede descargar. */
export function viewableType(mimeType: string): string | null {
  if (mimeType === "application/pdf") return mimeType;
  // Markdown se abre como texto: no todos los navegadores lo muestran con su propio tipo.
  if (mimeType === "text/plain" || mimeType === "text/markdown") return "text/plain;charset=utf-8";
  return null;
}

/**
 * Abre el archivo original en una pestaña nueva, en la página citada si es un PDF. Los formatos que
 * el navegador no muestra (DOCX) se descargan con su nombre.
 */
export async function openOriginal(
  document: Pick<KbDocument, "mime_type" | "source_filename">,
  page: number | null,
  fetchFile: () => Promise<Blob>,
): Promise<void> {
  const type = viewableType(document.mime_type);
  // La pestaña se abre antes de descargar: después, el navegador la bloquearía como emergente.
  const tab = type ? window.open("", "_blank") : null;
  let url: string;
  try {
    const blob = await fetchFile();
    url = URL.createObjectURL(type ? new Blob([blob], { type }) : blob);
  } catch (error) {
    tab?.close();
    throw error;
  }
  setTimeout(() => URL.revokeObjectURL(url), REVOKE_MS);

  if (tab) {
    tab.opener = null;
    tab.location.replace(type === "application/pdf" && page ? `${url}#page=${page}` : url);
    return;
  }
  const link = window.document.createElement("a");
  link.href = url;
  link.download = document.source_filename;
  link.click();
}
