"use client";

import { useRef, useState, type DragEvent } from "react";

import { formatBadge, formatBytes } from "@/lib/labels";
import { IconAlert, IconUpload, IconX } from "./icons";

interface Props {
  file: File | null;
  error: string | null;
  acceptedExtensions: string[];
  disabled?: boolean;
  onFile: (file: File) => void;
  onClear: () => void;
  onSample: () => void;
}

export function UploadDropzone({
  file,
  error,
  acceptedExtensions,
  disabled = false,
  onFile,
  onClear,
  onSample,
}: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const openPicker = () => {
    if (disabled) return;
    inputRef.current?.click();
  };

  const handleDragOver = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    if (disabled) return;
    event.dataTransfer.dropEffect = "copy";
    if (!dragging) setDragging(true);
  };

  const handleDragLeave = (event: DragEvent<HTMLDivElement>) => {
    if (event.currentTarget.contains(event.relatedTarget as Node | null)) return;
    setDragging(false);
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    if (disabled) return;
    const dropped = event.dataTransfer.files?.[0];
    if (dropped) onFile(dropped);
  };

  const quickFormats = acceptedExtensions
    .filter((ext) => ext !== ".htm" && ext !== ".markdown")
    .map((ext) => ext.slice(1).toUpperCase())
    .join(" · ");

  return (
    <div>
      <input
        ref={inputRef}
        type="file"
        className="sr-only"
        accept={acceptedExtensions.join(",")}
        disabled={disabled}
        onChange={(event) => {
          const picked = event.target.files?.[0];
          if (picked) onFile(picked);
          event.target.value = "";
        }}
        tabIndex={-1}
        aria-hidden="true"
      />

      <div
        className={`dropzone rounded-2xl ${dragging ? "is-dragging" : ""} ${
          file ? "border-solid bg-card p-0 shadow-card" : ""
        }`}
        onDragOver={handleDragOver}
        onDragEnter={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        data-dragging={dragging ? "true" : "false"}
      >
        {file ? (
          <div className="flex w-full flex-col gap-4 p-5 sm:flex-row sm:items-center sm:p-6">
            <div className="flex min-w-0 flex-1 items-center gap-4">
              <div className="grid h-14 w-14 shrink-0 place-items-center rounded-xl bg-ink font-display text-[13px] font-bold tracking-wide text-cream">
                {formatBadge(file.name)}
              </div>
              <div className="min-w-0 flex-1">
                <p className="text-[10px] font-bold uppercase tracking-[0.2em] text-accent">
                  Document prêt
                </p>
                <p
                  className="mt-0.5 truncate font-display text-xl font-semibold text-ink"
                  title={file.name}
                >
                  {file.name}
                </p>
                <p className="mt-1 text-xs text-muted">
                  {formatBytes(file.size)} · glissez un autre fichier pour le remplacer
                </p>
              </div>
            </div>
            <div className="flex shrink-0 items-center gap-1.5 self-end sm:self-auto">
              <button
                type="button"
                onClick={openPicker}
                disabled={disabled}
                className="btn btn-ghost btn-sm"
              >
                Changer
              </button>
              <button
                type="button"
                onClick={onClear}
                disabled={disabled}
                aria-label="Retirer le fichier sélectionné"
                title="Retirer le fichier"
                className="btn-quiet !p-2"
              >
                <IconX className="h-4 w-4" />
              </button>
            </div>
          </div>
        ) : (
          <div className="flex flex-col items-center px-5 py-9 sm:px-8 sm:py-11">
            <button
              type="button"
              onClick={openPicker}
              disabled={disabled}
              className="group flex w-full flex-col items-center rounded-xl text-center focus-visible:outline-none"
              aria-label="Choisir un document à traduire, ou glissez-le dans ce cadre"
            >
              <span className="relative grid h-16 w-16 place-items-center rounded-full border border-line bg-card text-accent shadow-card transition-transform duration-200 group-hover:-translate-y-1">
                <IconUpload className="h-7 w-7" />
                <span
                  className="absolute -right-1 -top-1 h-3.5 w-3.5 rounded-full border-2 border-card bg-accent"
                  aria-hidden="true"
                />
              </span>
              <span className="mt-4 font-display text-[1.65rem] font-semibold leading-tight text-ink">
                Glissez votre document ici
              </span>
              <span className="mt-1 text-sm text-muted">
                ou{" "}
                <span className="font-semibold text-ink underline decoration-accent decoration-2 underline-offset-4 group-hover:text-accent">
                  parcourez votre ordinateur
                </span>
              </span>
              <span className="mt-4 rounded-full border border-line bg-paper/70 px-3 py-1 text-[10.5px] font-bold uppercase tracking-[0.16em] text-ink-soft">
                {quickFormats}
              </span>
              <span className="mt-2.5 text-[11px] text-muted">
                Taille, pages et nombre de mots illimités
              </span>
            </button>

            <div className="mt-4 flex items-center gap-2 text-xs text-muted">
              <span aria-hidden="true">Pas de fichier sous la main ?</span>
              <button
                type="button"
                onClick={onSample}
                disabled={disabled}
                className="font-semibold text-ink underline decoration-accent decoration-2 underline-offset-4 transition-colors hover:text-accent disabled:opacity-50"
              >
                Essayez avec un extrait
              </button>
            </div>
          </div>
        )}
      </div>

      {error && (
        <p
          role="alert"
          className="mt-3 flex items-start gap-2 text-sm font-medium leading-snug text-accent-deep"
        >
          <IconAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </p>
      )}
    </div>
  );
}
