import type { JobStatus } from "./types";

export const TERMINAL_STATUSES: ReadonlySet<JobStatus> = new Set<JobStatus>([
  "completed",
  "failed",
  "cancelled",
]);

export const ACTIVE_STATUSES: ReadonlySet<JobStatus> = new Set<JobStatus>([
  "queued",
  "extracting",
  "translating",
  "rebuilding",
]);

export const STATUS_LABELS: Record<JobStatus, string> = {
  queued: "En file d'attente",
  extracting: "Analyse du document",
  translating: "Traduction en cours",
  rebuilding: "Reconstruction du document",
  completed: "Traduction terminée",
  failed: "Échec de la traduction",
  cancelled: "Tâche annulée",
};

export const LANGUAGES: ReadonlyArray<{ value: string; label: string }> = [
  { value: "auto", label: "Détection automatique" },
  { value: "en", label: "Anglais" },
  { value: "es", label: "Espagnol" },
  { value: "de", label: "Allemand" },
  { value: "it", label: "Italien" },
  { value: "pt", label: "Portugais" },
  { value: "nl", label: "Néerlandais" },
  { value: "ru", label: "Russe" },
  { value: "pl", label: "Polonais" },
  { value: "sv", label: "Suédois" },
  { value: "da", label: "Danois" },
  { value: "no", label: "Norvégien" },
  { value: "fi", label: "Finnois" },
  { value: "cs", label: "Tchèque" },
  { value: "ro", label: "Roumain" },
  { value: "el", label: "Grec" },
  { value: "tr", label: "Turc" },
  { value: "uk", label: "Ukrainien" },
  { value: "ar", label: "Arabe" },
  { value: "he", label: "Hébreu" },
  { value: "zh", label: "Chinois" },
  { value: "ja", label: "Japonais" },
  { value: "ko", label: "Coréen" },
];

export const ERROR_HINTS: Record<string, string> = {
  ocr_unavailable:
    "Cette page est une image scannée : installez Tesseract OCR et le paquet de langue sur le serveur, puis reprenez la tâche.",
  ocr_required:
    "Ce PDF ne contient que des pages scannées et l'OCR est désactivé. Activez OCR_ENABLED=1 et installez Tesseract sur le serveur.",
  provider_unavailable:
    "Le fournisseur choisi ne répond pas. Vérifiez sa configuration côté serveur (OLLAMA_BASE_URL, LIBRETRANSLATE_URL, clés API…) ou choisissez « Automatique ».",
  provider_unknown:
    "Ce fournisseur n'est pas configuré sur le serveur. Choisissez « Automatique » ou un fournisseur disponible.",
  auth: "La clé API du fournisseur a été refusée. Corrigez-la côté serveur, puis reprenez la tâche : les lots déjà traduits seront réutilisés.",
  timeout:
    "Le fournisseur n'a pas répondu dans le délai imparti. La reprise réutilise les lots déjà traduits et ne recommence pas tout.",
  temporary:
    "Le fournisseur a rencontré une panne temporaire. La reprise réutilise les lots déjà traduits.",
  integrity_error:
    "Le contrôle de fidélité a bloqué la publication : aucun fichier incomplet n'est proposé. Corrigez le glossaire ou le fournisseur, puis reprenez la tâche.",
  rebuild_error:
    "La reconstruction du document a échoué. Le fichier source n'a pas été modifié ; vous pouvez reprendre la tâche.",
};

export function statusLabel(status: JobStatus | null | undefined): string {
  return status ? STATUS_LABELS[status] : "—";
}

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return new Intl.NumberFormat("fr-FR").format(value);
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "—";
  if (bytes < 1024) return `${bytes} o`;
  const units = ["Ko", "Mo", "Go", "To"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const digits = value >= 100 ? 0 : value >= 10 ? 1 : 2;
  return `${value.toLocaleString("fr-FR", { maximumFractionDigits: digits })} ${units[unit]}`;
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return "—";
  if (seconds < 1) return "moins d'une seconde";
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  if (minutes < 60) return rest > 0 ? `${minutes} min ${rest} s` : `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  return `${hours} h ${minutes % 60} min`;
}

export function extensionOf(filename: string): string {
  const index = filename.lastIndexOf(".");
  if (index <= 0 || index === filename.length - 1) return "";
  return filename.slice(index).toLowerCase();
}

export function formatBadge(filename: string): string {
  const ext = extensionOf(filename);
  if (!ext) return "DOC";
  if (ext === ".markdown") return "MD";
  if (ext === ".htm") return "HTML";
  return ext.slice(1).toUpperCase();
}
