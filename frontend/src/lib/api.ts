import type { AppConfig, JobOptions, JobState } from "./types";

/** URL de base de l'API FastAPI. Surchargeable via NEXT_PUBLIC_API_URL au build. */
export const API_BASE = (
  process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

export class ApiError extends Error {
  status: number;

  constructor(message: string, status = 0) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

export function downloadUrl(jobId: string): string {
  return apiUrl(`/api/jobs/${encodeURIComponent(jobId)}/download`);
}

export function docsUrl(): string {
  return apiUrl("/api/docs");
}

export function errorMessage(error: unknown, fallback = "Une erreur inattendue est survenue."): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

function detailFromBody(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) return detail;
    if (Array.isArray(detail)) {
      const parts = detail
        .map((item) => {
          if (item && typeof item === "object" && "msg" in item) {
            return String((item as { msg?: unknown }).msg ?? "");
          }
          return "";
        })
        .filter(Boolean);
      if (parts.length) return `Requête invalide — ${parts.join(" ; ")}`;
    }
  }
  return `Le serveur a répondu avec le code HTTP ${status}.`;
}

async function parseError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    return detailFromBody(body, response.status);
  } catch {
    return `Le serveur a répondu avec le code HTTP ${response.status}.`;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(apiUrl(path), { cache: "no-store", ...init });
  } catch {
    throw new ApiError(
      `Impossible de joindre l'API sur ${API_BASE}. Vérifiez que le serveur FastAPI est démarré.`,
      0,
    );
  }
  if (!response.ok) {
    throw new ApiError(await parseError(response), response.status);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export async function fetchConfig(signal?: AbortSignal): Promise<AppConfig> {
  let response: Response;
  try {
    response = await fetch(apiUrl("/api/config"), { cache: "no-store", signal });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError(
      `Impossible de joindre l'API sur ${API_BASE}. Vérifiez que le serveur FastAPI est démarré.`,
      0,
    );
  }
  if (!response.ok) {
    throw new ApiError(await parseError(response), response.status);
  }
  return (await response.json()) as AppConfig;
}

export async function getJob(jobId: string): Promise<JobState> {
  return request<JobState>(`/api/jobs/${encodeURIComponent(jobId)}`);
}

export async function cancelJob(jobId: string): Promise<JobState> {
  return request<JobState>(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
}

export async function resumeJob(jobId: string): Promise<JobState> {
  return request<JobState>(`/api/jobs/${encodeURIComponent(jobId)}/resume`, { method: "POST" });
}

export async function deleteJob(jobId: string): Promise<void> {
  await request<void>(`/api/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
}

export interface CreateJobHandlers {
  onUploadProgress?: (percent: number) => void;
  signal?: AbortSignal;
}

/**
 * Téléverse le fichier en streaming (XHR pour la progression réelle) avec les
 * options de traduction. Aucune clé API n'est jamais envoyée par le navigateur.
 */
export function createJob(
  file: File,
  options: JobOptions,
  handlers: CreateJobHandlers = {},
): Promise<JobState> {
  return new Promise((resolve, reject) => {
    if (handlers.signal?.aborted) {
      reject(new DOMException("Téléversement annulé", "AbortError"));
      return;
    }
    const xhr = new XMLHttpRequest();
    xhr.open("POST", apiUrl("/api/jobs"));
    xhr.responseType = "text";
    xhr.setRequestHeader("Accept", "application/json");

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        handlers.onUploadProgress?.(Math.min(100, Math.round((event.loaded / event.total) * 100)));
      }
    };
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        body = null;
      }
      if (xhr.status === 202 && body && typeof body === "object") {
        handlers.onUploadProgress?.(100);
        resolve(body as JobState);
        return;
      }
      reject(new ApiError(detailFromBody(body, xhr.status), xhr.status));
    };
    xhr.onerror = () => {
      reject(
        new ApiError(
          `Le téléversement vers ${API_BASE} a échoué : le serveur est injoignable ou la connexion a été interrompue.`,
          0,
        ),
      );
    };
    xhr.onabort = () => reject(new DOMException("Téléversement annulé", "AbortError"));
    xhr.ontimeout = () => reject(new ApiError("Le téléversement a expiré avant la fin.", 0));

    handlers.signal?.addEventListener("abort", () => xhr.abort(), { once: true });

    const form = new FormData();
    form.append("file", file, file.name);
    form.append("options", JSON.stringify(options));
    xhr.send(form);
  });
}

export interface JobEventHandlers {
  onState: (job: JobState) => void;
  onDone: (payload: { id: string; status: string }) => void;
  onServerError?: (detail: string) => void;
}

/**
 * S'abonne au flux SSE de progression (`state` puis `done`). Retourne une
 * fonction de désabonnement. En cas d'erreur réseau, le composant appelant
 * garde un sondage périodique de secours.
 */
export function subscribeJobEvents(jobId: string, handlers: JobEventHandlers): () => void {
  if (typeof window === "undefined" || typeof EventSource === "undefined") {
    return () => undefined;
  }
  const source = new EventSource(apiUrl(`/api/jobs/${encodeURIComponent(jobId)}/events`));

  const handleState = (event: Event) => {
    try {
      handlers.onState(JSON.parse((event as MessageEvent<string>).data) as JobState);
    } catch {
      /* trame ignorée */
    }
  };
  const handleDone = (event: Event) => {
    try {
      handlers.onDone(JSON.parse((event as MessageEvent<string>).data) as { id: string; status: string });
    } catch {
      handlers.onDone({ id: jobId, status: "completed" });
    }
    source.close();
  };
  const handleError = (event: Event) => {
    const data = (event as MessageEvent<string>).data;
    if (typeof data === "string" && data.length > 0) {
      try {
        const payload = JSON.parse(data) as { detail?: string };
        handlers.onServerError?.(payload.detail || "La tâche n'est plus accessible.");
      } catch {
        handlers.onServerError?.("La tâche n'est plus accessible.");
      }
      source.close();
    }
  };

  source.addEventListener("state", handleState);
  source.addEventListener("done", handleDone);
  source.addEventListener("error", handleError);

  return () => {
    source.removeEventListener("state", handleState);
    source.removeEventListener("done", handleDone);
    source.removeEventListener("error", handleError);
    source.close();
  };
}
