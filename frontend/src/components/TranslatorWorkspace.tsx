"use client";

import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import {
  API_BASE,
  ApiError,
  cancelJob,
  createJob,
  deleteJob,
  errorMessage,
  getJob,
  resumeJob,
  subscribeJobEvents,
} from "@/lib/api";
import { TERMINAL_STATUSES, extensionOf } from "@/lib/labels";
import type { JobOptions, JobState } from "@/lib/types";
import { useConfig } from "./ConfigProvider";
import { JobPanel } from "./JobPanel";
import { OptionsPanel, type GlossaryRow } from "./OptionsPanel";
import { PreviewPanel } from "./PreviewPanel";
import { UploadDropzone } from "./UploadDropzone";
import { IconAlert, IconArrowRight, IconRefresh, IconShield } from "./icons";

const LAST_JOB_KEY = "tff:derniere-tache";

const SAMPLE_TEXT = `The old lighthouse stood at the edge of the harbor. Every evening, the keeper climbed the narrow stairs and lit the lamp. The village waited for its light, and the boats returned to the port.

This short English text is a sample. Replace it with your own document: every paragraph, table, image and page is preserved.`;

function readSavedJob(): string | null {
  try {
    return window.localStorage.getItem(LAST_JOB_KEY);
  } catch {
    return null;
  }
}

function writeSavedJob(jobId: string | null): void {
  try {
    if (jobId) window.localStorage.setItem(LAST_JOB_KEY, jobId);
    else window.localStorage.removeItem(LAST_JOB_KEY);
  } catch {
    /* stockage local indisponible : sans conséquence */
  }
}

export function TranslatorWorkspace() {
  const { config, online, refresh } = useConfig();

  // --- Sélection du fichier et options -------------------------------------
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const [provider, setProvider] = useState("auto");
  const [providerTouched, setProviderTouched] = useState(false);
  const [sourceLang, setSourceLang] = useState("auto");
  const [preserveNames, setPreserveNames] = useState(true);
  const [preserveCodes, setPreserveCodes] = useState(true);
  const [glossary, setGlossary] = useState<GlossaryRow[]>([]);
  const glossaryIdRef = useRef(1);

  // --- Cycle de vie de la tâche --------------------------------------------
  const [phase, setPhase] = useState<"idle" | "uploading" | "tracking">("idle");
  const [uploadPercent, setUploadPercent] = useState(0);
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<JobState | null>(null);
  const [watchToken, setWatchToken] = useState(0);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"cancel" | "resume" | "delete" | null>(null);
  const restoredRef = useRef(false);

  const acceptedExtensions = useMemo(
    () =>
      Array.from(new Set(config.formats.flatMap((format) => format.extensions)))
        .sort()
        .map((ext) => ext.toLowerCase()),
    [config.formats],
  );

  const formatsById = useMemo(() => {
    const map = new Map<string, string>();
    for (const format of config.formats) map.set(format.format_id, format.label);
    return map;
  }, [config.formats]);

  // Fournisseur par défaut du serveur (tant que l'utilisateur n'a rien changé).
  useEffect(() => {
    if (online !== true) return;
    const desired = config.default_provider || "auto";
    const desiredExists =
      desired === "auto" || config.providers.some((item) => item.id === desired);
    const fallback = desiredExists ? desired : "auto";
    setProvider((current) => {
      if (!providerTouched) return current === fallback ? current : fallback;
      if (current !== "auto" && !config.providers.some((item) => item.id === current)) {
        return "auto";
      }
      return current;
    });
  }, [online, config.default_provider, config.providers, providerTouched]);

  // Reprise de la dernière tâche après un rechargement de page.
  useEffect(() => {
    if (restoredRef.current) return;
    restoredRef.current = true;
    const saved = readSavedJob();
    if (!saved) return;
    getJob(saved)
      .then((restored) => {
        setJob(restored);
        setJobId(restored.id);
        setPhase("tracking");
        setWatchToken((value) => value + 1);
      })
      .catch((error) => {
        if (error instanceof ApiError && error.status === 404) writeSavedJob(null);
      });
  }, []);

  // Suivi en temps réel : SSE + sondage de secours toutes les 1,5 s.
  useEffect(() => {
    if (!jobId) return;
    let disposed = false;
    let teardown: (() => void) | null = null;
    const stop = () => {
      if (teardown) {
        teardown();
        teardown = null;
      }
    };
    const apply = (next: JobState) => {
      if (disposed) return;
      setJob(next);
      if (TERMINAL_STATUSES.has(next.status)) stop();
    };
    const unsubscribe = subscribeJobEvents(jobId, {
      onState: apply,
      onDone: () => {
        getJob(jobId).then(apply).catch(() => undefined);
      },
      onServerError: (detail) => {
        if (disposed) return;
        setActionError(detail);
        stop();
      },
    });
    const timer = window.setInterval(() => {
      getJob(jobId)
        .then(apply)
        .catch((error) => {
          if (disposed) return;
          if (error instanceof ApiError && error.status === 404) {
            setActionError("Cette tâche n'existe plus sur le serveur.");
            stop();
          }
        });
    }, 1500);
    teardown = () => {
      unsubscribe();
      window.clearInterval(timer);
    };
    getJob(jobId)
      .then(apply)
      .catch(() => undefined);
    return () => {
      disposed = true;
      stop();
    };
  }, [jobId, watchToken]);

  // --- Fichier --------------------------------------------------------------
  const validateFile = (candidate: File): string | null => {
    const ext = extensionOf(candidate.name);
    if (!ext) {
      return `Le fichier « ${candidate.name} » n'a pas d'extension : impossible d'identifier son format. Extensions acceptées : ${acceptedExtensions.join(", ")}.`;
    }
    if (!acceptedExtensions.includes(ext)) {
      return `Le format « ${ext} » n'est pas pris en charge. Extensions acceptées : ${acceptedExtensions.join(", ")}.`;
    }
    if (candidate.size === 0) {
      return "Ce fichier est vide (0 octet) : il n'y a rien à traduire.";
    }
    return null;
  };

  const handleFile = (candidate: File) => {
    setFormError(null);
    const problem = validateFile(candidate);
    if (problem) {
      setFileError(problem);
      return;
    }
    setFileError(null);
    setFile(candidate);
  };

  const handleSample = () => {
    const sample = new File([SAMPLE_TEXT], "extrait-essai.txt", { type: "text/plain" });
    handleFile(sample);
  };

  // --- Glossaire -------------------------------------------------------------
  const addGlossaryRow = () => {
    const id = glossaryIdRef.current;
    glossaryIdRef.current += 1;
    setGlossary((rows) => [...rows, { id, source: "", target: "" }]);
  };
  const updateGlossaryRow = (id: number, field: "source" | "target", value: string) => {
    setGlossary((rows) => rows.map((row) => (row.id === id ? { ...row, [field]: value } : row)));
  };
  const removeGlossaryRow = (id: number) => {
    setGlossary((rows) => rows.filter((row) => row.id !== id));
  };

  // --- Envoi -----------------------------------------------------------------
  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (phase !== "idle") return;
    if (!file) {
      setFormError("Choisissez d'abord un document à traduire (glissez-le dans le cadre ou parcourez vos fichiers).");
      return;
    }
    const incomplete = glossary.some(
      (row) => (row.source.trim() !== "") !== (row.target.trim() !== ""),
    );
    if (incomplete) {
      setFormError(
        "Glossaire : chaque ligne doit contenir un terme source et sa traduction imposée. Complétez-la ou retirez-la.",
      );
      return;
    }
    const options: JobOptions = {
      source_lang: sourceLang,
      target_lang: "fr",
      preserve_names: preserveNames,
      preserve_codes: preserveCodes,
      glossary: glossary
        .filter((row) => row.source.trim() && row.target.trim())
        .map((row) => ({ source: row.source.trim(), target: row.target.trim() })),
      provider,
    };

    setFormError(null);
    setActionError(null);
    setJob(null);
    setJobId(null);
    setUploadPercent(0);
    setPhase("uploading");
    try {
      const created = await createJob(file, options, {
        onUploadProgress: (percent) => setUploadPercent(percent),
      });
      writeSavedJob(created.id);
      setJob(created);
      setJobId(created.id);
      setWatchToken((value) => value + 1);
      setPhase("tracking");
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        setPhase("idle");
        return;
      }
      setFormError(errorMessage(error, "Le téléversement a échoué."));
      setPhase("idle");
    }
  };

  // --- Actions sur la tâche --------------------------------------------------
  const handleCancel = async () => {
    if (!jobId || busy) return;
    setBusy("cancel");
    setActionError(null);
    try {
      const updated = await cancelJob(jobId);
      setJob(updated);
    } catch (error) {
      setActionError(errorMessage(error, "L'annulation a échoué."));
    } finally {
      setBusy(null);
    }
  };

  const handleResume = async () => {
    if (!jobId || busy) return;
    setBusy("resume");
    setActionError(null);
    try {
      const updated = await resumeJob(jobId);
      setJob(updated);
      setWatchToken((value) => value + 1);
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        resetWorkspace();
        return;
      }
      setActionError(errorMessage(error, "La reprise a échoué."));
    } finally {
      setBusy(null);
    }
  };

  const resetWorkspace = () => {
    writeSavedJob(null);
    setFile(null);
    setFileError(null);
    setFormError(null);
    setActionError(null);
    setJob(null);
    setJobId(null);
    setPhase("idle");
    setUploadPercent(0);
    setWatchToken(0);
    setBusy(null);
    refresh();
  };

  const handleDelete = async () => {
    if (!jobId || busy) return;
    if (
      typeof window !== "undefined" &&
      !window.confirm("Supprimer définitivement cette tâche et ses fichiers sur le serveur ?")
    ) {
      return;
    }
    setBusy("delete");
    setActionError(null);
    try {
      await deleteJob(jobId);
      resetWorkspace();
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        resetWorkspace();
        return;
      }
      setActionError(errorMessage(error, "La suppression a échoué."));
      setBusy(null);
    }
  };

  const idle = phase === "idle";
  const formatLabel = job ? formatsById.get(job.format) ?? job.format.toUpperCase() : null;

  return (
    <section id="atelier" className="relative scroll-mt-20 py-14 sm:py-20">
      <div className="mx-auto max-w-6xl px-5 sm:px-8">
        <div className="mb-8 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="kicker text-accent">
              <span className="h-px w-7 bg-accent" aria-hidden="true" />
              L&apos;atelier
            </p>
            <h2 className="mt-3 font-display text-4xl font-semibold tracking-tight text-ink sm:text-5xl">
              Déposez. Traduisez. Téléchargez.
            </h2>
          </div>
          <p className="max-w-sm text-sm leading-relaxed text-muted">
            Chaque document est pris en charge intégralement, sans plafond de taille ni de pages.
            La progression s&apos;affiche page par page et chapitre par chapitre, et la tâche
            survit à la fermeture de l&apos;onglet.
          </p>
        </div>

        {online === false && (
          <div className="mb-5 flex flex-col gap-3 rounded-2xl border border-ochre/35 bg-ochre-tint/60 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
            <p className="flex items-start gap-2 text-xs leading-relaxed text-ink-soft">
              <IconAlert className="mt-0.5 h-4 w-4 shrink-0 text-ochre" />
              <span>
                <strong className="font-semibold text-ink">API injoignable.</strong> Démarrez le
                serveur FastAPI sur{" "}
                <code className="rounded bg-card px-1.5 py-0.5 font-mono text-[11px]">
                  {API_BASE}
                </code>{" "}
                puis réessayez.
              </span>
            </p>
            <button type="button" onClick={refresh} className="btn btn-ghost btn-sm shrink-0">
              <IconRefresh className="h-3.5 w-3.5" /> Réessayer
            </button>
          </div>
        )}

        <div className="overflow-hidden rounded-[26px] border border-line bg-card shadow-[var(--shadow-sheet)]">
          <form
            onSubmit={handleSubmit}
            className="grid lg:grid-cols-[minmax(0,1.22fr)_minmax(0,0.78fr)]"
            noValidate
          >
            {/* Colonne principale */}
            <div className="min-w-0 p-5 sm:p-8">
              {idle ? (
                <>
                  <UploadDropzone
                    file={file}
                    error={fileError}
                    acceptedExtensions={acceptedExtensions}
                    disabled={phase !== "idle"}
                    onFile={handleFile}
                    onClear={() => {
                      setFile(null);
                      setFileError(null);
                    }}
                    onSample={handleSample}
                  />

                  <div className="mt-5 flex flex-col-reverse gap-4 sm:flex-row sm:items-center sm:justify-between">
                    <p className="flex items-start gap-2 text-xs leading-relaxed text-muted">
                      <IconShield className="mt-0.5 h-4 w-4 shrink-0 text-sage" />
                      Gratuit et sans plafond · vos fichiers restent sur votre serveur, aucune
                      télémétrie.
                    </p>
                    <button
                      type="submit"
                      disabled={!file}
                      className="btn btn-primary sm:min-w-[220px]"
                    >
                      Traduire en français
                      <IconArrowRight className="h-4 w-4" />
                    </button>
                  </div>

                  {formError && (
                    <p
                      role="alert"
                      className="mt-4 flex items-start gap-2 rounded-xl border border-accent/25 bg-accent-tint/60 px-4 py-3 text-sm font-medium leading-snug text-accent-deep"
                    >
                      <IconAlert className="mt-0.5 h-4 w-4 shrink-0" />
                      <span>{formError}</span>
                    </p>
                  )}
                </>
              ) : (
                <JobPanel
                  phase={phase}
                  job={job}
                  uploadPercent={uploadPercent}
                  filename={file?.name ?? job?.filename ?? null}
                  formatLabel={formatLabel}
                  error={actionError}
                  busy={busy}
                  onCancel={handleCancel}
                  onResume={handleResume}
                  onDelete={handleDelete}
                  onReset={resetWorkspace}
                />
              )}
            </div>

            {/* Colonne latérale */}
            <aside className="min-w-0 border-t border-line bg-paper/45 p-5 sm:p-8 lg:border-l lg:border-t-0">
              {idle ? (
                <OptionsPanel
                  config={config}
                  provider={provider}
                  onProviderChange={(value) => {
                    setProviderTouched(true);
                    setProvider(value);
                  }}
                  sourceLang={sourceLang}
                  onSourceLangChange={setSourceLang}
                  preserveNames={preserveNames}
                  onPreserveNamesChange={setPreserveNames}
                  preserveCodes={preserveCodes}
                  onPreserveCodesChange={setPreserveCodes}
                  glossary={glossary}
                  onAddGlossaryRow={addGlossaryRow}
                  onUpdateGlossaryRow={updateGlossaryRow}
                  onRemoveGlossaryRow={removeGlossaryRow}
                />
              ) : (
                <PreviewPanel
                  preview={job?.preview ?? null}
                  filename={job?.filename ?? file?.name ?? null}
                  formatLabel={formatLabel}
                  loading={phase === "uploading" || job?.status === "queued"}
                />
              )}
            </aside>
          </form>
        </div>

        <p className="mx-auto mt-5 max-w-3xl text-center text-xs leading-relaxed text-muted">
          Aucun plafond applicatif de mots, de pages, de fichiers ou de taille. Seules les limites
          de votre hébergement ou du fournisseur de traduction que vous choisissez peuvent
          s&apos;appliquer — elles sont alors affichées telles quelles dans le message d&apos;erreur.
        </p>
      </div>
    </section>
  );
}
