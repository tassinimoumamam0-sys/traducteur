"use client";

import { downloadUrl } from "@/lib/api";
import {
  ERROR_HINTS,
  formatBytes,
  formatDuration,
  formatNumber,
  statusLabel,
} from "@/lib/labels";
import type { JobState, JobStatus } from "@/lib/types";
import {
  IconAlert,
  IconCheck,
  IconDownload,
  IconRefresh,
  IconShield,
  IconStop,
  IconTrash,
  IconX,
} from "./icons";

interface Props {
  phase: "uploading" | "tracking";
  job: JobState | null;
  uploadPercent: number;
  filename: string | null;
  formatLabel: string | null;
  error: string | null;
  busy: "cancel" | "resume" | "delete" | null;
  onCancel: () => void;
  onResume: () => void;
  onDelete: () => void;
  onReset: () => void;
}

function Metric({
  label,
  value,
  hint,
}: {
  label: string;
  value: string;
  hint?: string;
}) {
  return (
    <div className="min-w-0 rounded-xl border border-line bg-paper/60 px-3 py-2.5">
      <dt className="text-[10px] font-bold uppercase tracking-[0.14em] text-muted">{label}</dt>
      <dd className="mt-1 flex items-baseline gap-1.5">
        <span className="truncate font-display text-[1.13rem] font-semibold leading-tight text-ink" title={value}>
          {value}
        </span>
        {hint && (
          <span className="shrink-0 rounded-full bg-ochre-tint px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-[0.1em] text-ochre">
            {hint}
          </span>
        )}
      </dd>
    </div>
  );
}

function IntegrityRow({ ok, title, detail }: { ok: boolean; title: string; detail: string }) {
  return (
    <li className="flex items-start gap-3">
      <span
        className={`mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full text-cream ${
          ok ? "bg-sage" : "bg-accent"
        }`}
      >
        {ok ? <IconCheck className="h-3 w-3" /> : <IconX className="h-3 w-3" />}
      </span>
      <div className="min-w-0">
        <p className="text-sm font-semibold leading-snug text-ink">{title}</p>
        <p className="mt-0.5 text-xs leading-relaxed text-ink-soft/85">{detail}</p>
      </div>
    </li>
  );
}

function WarningsBox({ warnings }: { warnings: string[] }) {
  if (warnings.length === 0) return null;
  return (
    <div className="mt-5 rounded-2xl border border-ochre/30 bg-ochre-tint/65 p-4">
      <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-ochre">À savoir</p>
      <ul className="mt-2 space-y-1.5">
        {warnings.map((warning, index) => (
          <li key={index} className="text-xs leading-relaxed text-ink-soft">
            {warning}
          </li>
        ))}
      </ul>
    </div>
  );
}

function UploadingView({ filename, uploadPercent }: { filename: string | null; uploadPercent: number }) {
  return (
    <div className="animate-rise">
      <p className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.2em] text-accent">
        <span className="live-dot h-2 w-2 rounded-full bg-accent" aria-hidden="true" />
        Téléversement
      </p>
      <h3 className="mt-3 font-display text-[1.8rem] font-semibold leading-tight text-ink sm:text-[2.05rem]">
        Envoi du document…
      </h3>
      <p className="mt-2 max-w-md text-sm leading-relaxed text-muted">
        {filename ? <span className="font-semibold text-ink-soft">{filename}</span> : "Votre document"}
        {" "}est écrit directement sur le disque du serveur, sans plafond de taille.
      </p>

      <div className="mt-7 flex items-end justify-between gap-4">
        <span className="text-xs font-semibold uppercase tracking-[0.14em] text-muted">
          {uploadPercent >= 100 ? "Finalisation de l'envoi…" : "Transfert en cours"}
        </span>
        <span className="font-display text-4xl font-semibold leading-none text-ink">
          {uploadPercent}
          <span className="text-xl text-muted"> %</span>
        </span>
      </div>
      <div
        className="progress-track mt-4"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={uploadPercent}
        aria-label="Progression du téléversement"
      >
        <div
          className={`progress-fill ${uploadPercent < 100 ? "is-active" : ""}`}
          style={{ width: `${Math.max(uploadPercent, 2)}%` }}
        />
      </div>
    </div>
  );
}

function ActiveView({
  job,
  busy,
  onCancel,
}: {
  job: JobState;
  busy: Props["busy"];
  onCancel: () => void;
}) {
  const percent = Math.max(0, Math.min(100, job.progress.percent || 0));
  const stepIndex =
    job.status === "extracting" ? 0 : job.status === "translating" ? 1 : job.status === "rebuilding" ? 2 : -1;
  const steps: Array<{ status: JobStatus; label: string }> = [
    { status: "extracting", label: "Analyse" },
    { status: "translating", label: "Traduction" },
    { status: "rebuilding", label: "Reconstruction" },
  ];
  const progress = job.progress;
  const showPages = progress.total_pages !== null && progress.total_pages !== undefined;
  const showChapters = progress.total_chapters !== null && progress.total_chapters !== undefined;
  const showEta =
    job.status === "translating" &&
    progress.eta_seconds !== null &&
    progress.eta_seconds !== undefined;
  const positionParts: string[] = [];
  if (progress.current_page) positionParts.push(`page ${progress.current_page}`);
  if (progress.current_chapter) positionParts.push(`chapitre « ${progress.current_chapter} »`);

  return (
    <div className="animate-rise">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.2em] text-accent">
          <span className="live-dot h-2 w-2 rounded-full bg-accent" aria-hidden="true" />
          {statusLabel(job.status)}
        </p>
        <span
          className="max-w-[55%] truncate rounded-full border border-line bg-paper/70 px-2.5 py-1 text-[11px] font-semibold text-ink-soft"
          title={job.filename}
        >
          {job.filename}
        </span>
      </div>

      <div className="mt-4 flex items-end justify-between gap-5">
        <h3 className="font-display text-[1.65rem] font-semibold leading-[1.12] text-ink sm:text-[1.95rem]">
          {progress.message || statusLabel(job.status)}
        </h3>
        <div className="shrink-0 text-right" aria-hidden="true">
          <span className="font-display text-[2.6rem] font-semibold leading-none text-ink">
            {percent.toFixed(0)}
          </span>
          <span className="ml-0.5 font-display text-xl text-muted">%</span>
        </div>
      </div>

      <div
        className="progress-track mt-5"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(percent)}
        aria-label="Progression de la traduction"
      >
        <div
          className={`progress-fill ${percent < 100 ? "is-active" : ""}`}
          style={{ width: `${Math.max(percent, 2)}%` }}
        />
      </div>

      <ol className="mt-5 grid grid-cols-3 gap-2" aria-label="Étapes du traitement">
        {steps.map((step, index) => {
          const state = index < stepIndex ? "done" : index === stepIndex ? "active" : "todo";
          return (
            <li
              key={step.status}
              className={`flex items-center gap-2 rounded-full border px-3 py-2 text-xs font-semibold ${
                state === "active"
                  ? "border-accent/40 bg-accent-tint/50 text-ink"
                  : state === "done"
                    ? "border-sage/30 bg-sage-tint/60 text-ink-soft"
                    : "border-line bg-paper/40 text-muted"
              }`}
              aria-current={state === "active" ? "step" : undefined}
            >
              {state === "done" ? (
                <span className="grid h-4 w-4 shrink-0 place-items-center rounded-full bg-sage text-cream">
                  <IconCheck className="h-2.5 w-2.5" />
                </span>
              ) : state === "active" ? (
                <span className="live-dot h-2 w-2 shrink-0 rounded-full bg-accent" aria-hidden="true" />
              ) : (
                <span className="h-2 w-2 shrink-0 rounded-full border border-line-strong" aria-hidden="true" />
              )}
              <span className="truncate">{step.label}</span>
            </li>
          );
        })}
      </ol>

      <dl className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-3">
        <Metric
          label="Lots traduits"
          value={`${progress.chunks_completed} / ${progress.chunks_total}`}
        />
        {showPages && (
          <Metric
            label="Pages"
            value={`${progress.completed_pages ?? 0} / ${progress.total_pages}`}
          />
        )}
        {showChapters && (
          <Metric
            label="Chapitres"
            value={`${progress.completed_chapters ?? 0} / ${progress.total_chapters}`}
          />
        )}
        {showEta && (
          <Metric label="Temps restant estimé" value={formatDuration(progress.eta_seconds)} />
        )}
        {progress.attempts > 1 && (
          <Metric label="Appels au moteur" value={String(progress.attempts)} />
        )}
        {job.provider_used_label && (
          <Metric
            label="Moteur"
            value={job.provider_used_label}
            hint={job.provider_is_demo ? "démo" : undefined}
          />
        )}
      </dl>

      {positionParts.length > 0 && (
        <p className="mt-4 rounded-lg border border-line/70 bg-paper/70 px-3 py-2 text-xs text-ink-soft">
          <span className="font-bold uppercase tracking-[0.14em] text-muted">Position · </span>
          {positionParts.join(" · ")}
        </p>
      )}

      {job.error && (
        <p
          role="alert"
          className="mt-4 flex items-start gap-2 rounded-xl border border-accent/25 bg-accent-tint/60 px-4 py-3 text-sm font-medium text-accent-deep"
        >
          <IconAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{job.error}</span>
        </p>
      )}

      <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-5">
        <p className="max-w-[19rem] text-xs leading-relaxed text-muted">
          La tâche continue côté serveur : vous pouvez fermer l&apos;onglet, elle reprendra
          automatiquement à votre retour.
        </p>
        <button
          type="button"
          onClick={onCancel}
          disabled={busy === "cancel"}
          className="btn btn-ghost btn-sm"
        >
          {busy === "cancel" ? (
            <>
              <span className="spinner" /> Annulation…
            </>
          ) : (
            <>
              <IconStop className="h-3.5 w-3.5" /> Annuler la tâche
            </>
          )}
        </button>
      </div>
    </div>
  );
}

function CompletedView({
  job,
  busy,
  onReset,
  onDelete,
}: {
  job: JobState;
  busy: Props["busy"];
  onReset: () => void;
  onDelete: () => void;
}) {
  const integrity = job.integrity;
  const verified = integrity?.verified ?? false;
  const stats = job.stats;
  const imagesTotal = integrity?.images_total ?? 0;
  const imagesUnchanged = integrity?.images_unchanged ?? 0;
  const assetsTotal = integrity?.assets_total ?? 0;
  const assetsUnchanged = integrity?.assets_unchanged ?? 0;
  const noText = stats.segments_total === 0;

  return (
    <div className="animate-rise">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.2em] text-sage">
            <span className="grid h-4 w-4 place-items-center rounded-full bg-sage text-cream">
              <IconCheck className="h-2.5 w-2.5" />
            </span>
            Traduction terminée
          </p>
          <h3 className="mt-3 break-words font-display text-[1.75rem] font-semibold leading-tight text-ink sm:text-[2.05rem]">
            {job.output_filename ?? "Document traduit"}
          </h3>
          <p className="mt-2 max-w-lg text-sm leading-relaxed text-muted">
            Votre document est prêt, dans son format {job.format.toUpperCase()} d&apos;origine et
            avec sa mise en page conservée.
          </p>
        </div>
        <div className="grid h-[74px] w-[74px] shrink-0 -rotate-[8deg] place-items-center rounded-full border-2 border-sage/70 text-sage">
          <div className="grid h-[60px] w-[60px] place-items-center rounded-full border border-dashed border-sage/50 text-center leading-none">
            <div>
              <IconShield className="mx-auto h-4 w-4" />
              <span className="mt-1 block text-[8px] font-extrabold uppercase tracking-[0.14em]">
                vérifié
              </span>
            </div>
          </div>
        </div>
      </div>

      <div className="mt-6 rounded-2xl border border-sage/25 bg-sage-tint/55 p-4 sm:p-5">
        <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-sage">
          Rapport d&apos;intégrité
        </p>
        <ul className="mt-3 space-y-3">
          <IntegrityRow
            ok={verified}
            title="Texte intégral"
            detail={
              noText
                ? "Aucun texte traduisible détecté : le document a été reconstruit à l'identique."
                : `${formatNumber(stats.segments_translated)} / ${formatNumber(stats.segments_total)} blocs traduits et réassemblés, aucun omis.`
            }
          />
          <IntegrityRow
            ok={verified && imagesUnchanged === imagesTotal}
            title="Images strictement intactes"
            detail={
              imagesTotal > 0
                ? `${formatNumber(imagesUnchanged)} / ${formatNumber(imagesTotal)} image${imagesTotal > 1 ? "s" : ""} identique${imagesTotal > 1 ? "s" : ""} à l'octet (empreinte SHA-256).`
                : "Aucune image détectée : rien n'a été régénéré ni modifié."
            }
          />
          <IntegrityRow
            ok={verified && assetsUnchanged === assetsTotal}
            title="Ressources du fichier"
            detail={`${formatNumber(assetsUnchanged)} / ${formatNumber(assetsTotal)} ressources non textuelles vérifiées avant et après reconstruction.`}
          />
        </ul>
        {integrity && integrity.notes.length > 0 && (
          <ul className="mt-4 space-y-1 border-t border-sage/20 pt-3 text-[11px] leading-relaxed text-ink-soft/80">
            {integrity.notes.map((note, index) => (
              <li key={index}>— {note}</li>
            ))}
          </ul>
        )}
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Metric label="Caractères traduits" value={formatNumber(stats.characters_total)} />
        <Metric label="Blocs de texte" value={formatNumber(stats.segments_total)} />
        <Metric label="Lots traités" value={formatNumber(stats.chunks_total)} />
        {imagesTotal > 0 ? (
          <Metric label="Images préservées" value={`${formatNumber(imagesUnchanged)} / ${formatNumber(imagesTotal)}`} />
        ) : (
          <Metric label="Ressources vérifiées" value={formatNumber(stats.assets_verified)} />
        )}
      </dl>

      <WarningsBox warnings={job.warnings} />

      {job.error && (
        <p
          role="alert"
          className="mt-4 flex items-start gap-2 rounded-xl border border-accent/25 bg-accent-tint/60 px-4 py-3 text-sm font-medium text-accent-deep"
        >
          <IconAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{job.error}</span>
        </p>
      )}

      <div className="mt-7 flex flex-wrap items-center gap-3 border-t border-line pt-6">
        <a href={downloadUrl(job.id)} className="btn btn-primary sm:min-w-[260px]">
          <IconDownload className="h-4 w-4" />
          Télécharger le document français
        </a>
        <button type="button" onClick={onReset} className="btn btn-ghost">
          Nouvelle traduction
        </button>
        <button
          type="button"
          onClick={onDelete}
          disabled={busy === "delete"}
          className="btn-quiet ml-auto"
        >
          {busy === "delete" ? (
            <>
              <span className="spinner h-3.5 w-3.5" /> Suppression…
            </>
          ) : (
            <>
              <IconTrash className="h-3.5 w-3.5" /> Supprimer la tâche
            </>
          )}
        </button>
      </div>
    </div>
  );
}

function UnsuccessfulView({
  job,
  busy,
  onResume,
  onReset,
  onDelete,
}: {
  job: JobState;
  busy: Props["busy"];
  onResume: () => void;
  onReset: () => void;
  onDelete: () => void;
}) {
  const cancelled = job.status === "cancelled";
  const hint = job.error_code ? ERROR_HINTS[job.error_code] : undefined;
  const chunksDone = job.stats.chunks_completed;
  const chunksTotal = job.stats.chunks_total;

  return (
    <div className="animate-rise">
      <p
        className={`flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.2em] ${
          cancelled ? "text-muted" : "text-accent"
        }`}
      >
        <span
          className={`grid h-4 w-4 place-items-center rounded-full text-cream ${
            cancelled ? "bg-muted" : "bg-accent"
          }`}
        >
          <IconX className="h-2.5 w-2.5" />
        </span>
        {cancelled ? "Tâche annulée" : "La traduction n'a pas abouti"}
      </p>
      <h3 className="mt-3 font-display text-[1.75rem] font-semibold leading-tight text-ink sm:text-[2rem]">
        {cancelled ? "Traitement interrompu." : "Aucun fichier incomplet ne sera livré."}
      </h3>

      <div
        role="alert"
        className={`mt-5 rounded-2xl border p-4 sm:p-5 ${
          cancelled ? "border-line bg-paper/70" : "border-accent/25 bg-accent-tint/55"
        }`}
      >
        <p className="text-sm font-semibold leading-relaxed text-ink">
          {cancelled
            ? job.error || "Traitement annulé par l'utilisateur."
            : job.error || "Erreur inconnue pendant la traduction."}
        </p>
        {job.error_code && (
          <p className="mt-2 text-[10px] font-bold uppercase tracking-[0.16em] text-muted">
            Code · <span className="text-accent-deep">{job.error_code}</span>
          </p>
        )}
        {!cancelled && hint && (
          <p className="mt-3 text-xs leading-relaxed text-ink-soft">{hint}</p>
        )}
      </div>

      {!cancelled && chunksTotal > 0 && chunksDone > 0 && (
        <p className="mt-4 text-xs leading-relaxed text-muted">
          <strong className="text-ink-soft">
            {chunksDone} / {chunksTotal} lots
          </strong>{" "}
          déjà traduits sont conservés sur le disque : la reprise ne retraduira pas ces lots.
        </p>
      )}

      {job.warnings.length > 0 && <WarningsBox warnings={job.warnings} />}

      <div className="mt-7 flex flex-wrap items-center gap-3 border-t border-line pt-6">
        <button
          type="button"
          onClick={onResume}
          disabled={busy === "resume"}
          className="btn btn-ink"
        >
          {busy === "resume" ? (
            <>
              <span className="spinner" /> Reprise en cours…
            </>
          ) : (
            <>
              <IconRefresh className="h-4 w-4" /> Reprendre la traduction
            </>
          )}
        </button>
        <button type="button" onClick={onReset} className="btn btn-ghost">
          Nouvelle traduction
        </button>
        <button
          type="button"
          onClick={onDelete}
          disabled={busy === "delete"}
          className="btn-quiet ml-auto"
        >
          {busy === "delete" ? (
            <>
              <span className="spinner h-3.5 w-3.5" /> Suppression…
            </>
          ) : (
            <>
              <IconTrash className="h-3.5 w-3.5" /> Supprimer la tâche
            </>
          )}
        </button>
      </div>
    </div>
  );
}

export function JobPanel({
  phase,
  job,
  uploadPercent,
  filename,
  formatLabel,
  error,
  busy,
  onCancel,
  onResume,
  onDelete,
  onReset,
}: Props) {
  return (
    <div aria-live="polite">
      {phase === "uploading" && !job && (
        <UploadingView filename={filename} uploadPercent={uploadPercent} />
      )}

      {job && job.status === "completed" && (
        <CompletedView job={job} busy={busy} onReset={onReset} onDelete={onDelete} />
      )}

      {job && (job.status === "failed" || job.status === "cancelled") && (
        <UnsuccessfulView
          job={job}
          busy={busy}
          onResume={onResume}
          onReset={onReset}
          onDelete={onDelete}
        />
      )}

      {job &&
        job.status !== "completed" &&
        job.status !== "failed" &&
        job.status !== "cancelled" && (
          <ActiveView job={job} busy={busy} onCancel={onCancel} />
        )}

      {phase === "tracking" && !job && (
        <div className="animate-rise">
          <p className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.2em] text-accent">
            <span className="live-dot h-2 w-2 rounded-full bg-accent" aria-hidden="true" />
            Connexion à la tâche
          </p>
          <h3 className="mt-3 font-display text-[1.8rem] font-semibold leading-tight text-ink">
            Chargement de l&apos;état…
          </h3>
          <p className="mt-2 text-sm text-muted">
            {filename ? `${filename} · ` : ""}
            récupération de la progression depuis le serveur.
          </p>
        </div>
      )}

      {job && formatLabel && phase === "tracking" && (
        <p className="sr-only">
          Fichier {job.filename}, format {formatLabel}, {formatBytes(job.size_bytes)}.
        </p>
      )}

      {error && (
        <p
          role="alert"
          className="mt-5 flex items-start gap-2 rounded-xl border border-accent/25 bg-accent-tint/60 px-4 py-3 text-sm font-medium text-accent-deep"
        >
          <IconAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </p>
      )}
    </div>
  );
}
