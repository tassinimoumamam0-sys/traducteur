"use client";

import { formatNumber } from "@/lib/labels";
import type { SourcePreview } from "@/lib/types";
import { IconBook } from "./icons";

interface Props {
  preview: SourcePreview | null;
  filename: string | null;
  formatLabel: string | null;
  loading?: boolean;
}

const MAX_BLOCKS = 8;

export function PreviewPanel({ preview, filename, formatLabel, loading = false }: Props) {
  return (
    <div className="flex h-full flex-col">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-[10px] font-bold uppercase tracking-[0.2em] text-muted">
            Aperçu de la source
          </p>
          <h3 className="mt-2 font-display text-[1.45rem] font-semibold leading-tight text-ink">
            Ce qui sera traduit
          </h3>
        </div>
        <span className="mt-1 grid h-9 w-9 shrink-0 place-items-center rounded-full border border-line bg-card text-ink-soft">
          <IconBook className="h-4 w-4" />
        </span>
      </div>

      {(filename || formatLabel) && (
        <p className="mt-2 truncate text-xs text-muted" title={filename ?? undefined}>
          {filename}
          {filename && formatLabel ? " · " : ""}
          {formatLabel}
        </p>
      )}

      {preview ? (
        <>
          <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1 border-y border-line/80 py-2.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-soft">
            <span>{formatNumber(preview.total_blocks)} bloc{preview.total_blocks > 1 ? "s" : ""}</span>
            <span className="h-1 w-1 rounded-full bg-line-strong" aria-hidden="true" />
            <span>{formatNumber(preview.total_characters)} caractères</span>
            <span className="h-1 w-1 rounded-full bg-line-strong" aria-hidden="true" />
            <span>traduction intégrale</span>
          </div>

          {preview.blocks.length === 0 ? (
            <p className="mt-4 text-sm leading-relaxed text-muted">
              Aucun bloc de texte détecté dans ce document : il sera reconstruit tel quel, sans
              modification.
            </p>
          ) : (
            <ol className="mt-4 space-y-4">
              {preview.blocks.slice(0, MAX_BLOCKS).map((block, index) => (
                <li key={index} className="border-l-2 border-line pl-3.5">
                  {block.label && (
                    <p className="mb-1 text-[10px] font-bold uppercase tracking-[0.16em] text-accent">
                      {block.label}
                    </p>
                  )}
                  <p className="whitespace-pre-wrap break-words text-[13px] leading-relaxed text-ink-soft">
                    {block.text}
                  </p>
                </li>
              ))}
            </ol>
          )}

          {preview.total_blocks > MAX_BLOCKS && (
            <p className="mt-4 text-[11px] italic leading-relaxed text-muted">
              + {formatNumber(preview.total_blocks - MAX_BLOCKS)} autre
              {preview.total_blocks - MAX_BLOCKS > 1 ? "s" : ""} bloc
              {preview.total_blocks - MAX_BLOCKS > 1 ? "s" : ""} — aperçu volontairement limité,
              la traduction couvre 100 % du document.
            </p>
          )}

          {preview.warnings.length > 0 && (
            <ul className="mt-4 space-y-1.5 rounded-xl border border-ochre/30 bg-ochre-tint/60 p-3 text-[11px] leading-relaxed text-ink-soft">
              {preview.warnings.slice(0, 3).map((warning, index) => (
                <li key={index}>{warning}</li>
              ))}
            </ul>
          )}
        </>
      ) : (
        <div className="mt-5" aria-live="polite">
          <div className="space-y-2.5" aria-hidden="true">
            <div className="h-2.5 w-1/3 animate-pulse rounded-full bg-paper-deep" />
            <div className="h-3 w-full animate-pulse rounded-full bg-paper-deep" />
            <div className="h-3 w-11/12 animate-pulse rounded-full bg-paper-deep" />
            <div className="h-3 w-4/5 animate-pulse rounded-full bg-paper-deep" />
            <div className="mt-4 h-2.5 w-1/4 animate-pulse rounded-full bg-paper-deep" />
            <div className="h-3 w-full animate-pulse rounded-full bg-paper-deep" />
            <div className="h-3 w-2/3 animate-pulse rounded-full bg-paper-deep" />
          </div>
          <p className="mt-4 text-xs text-muted">
            {loading
              ? "Lecture du document en cours : l'aperçu apparaîtra dès l'extraction terminée."
              : "L'aperçu source apparaîtra ici dès le début de l'analyse."}
          </p>
        </div>
      )}
    </div>
  );
}
