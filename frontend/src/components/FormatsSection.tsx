"use client";

import { useConfig } from "./ConfigProvider";
import { IconCheck } from "./icons";

const FORMAT_ORDER = ["epub", "pdf", "docx", "odt", "rtf", "html", "md", "txt"];

export function FormatsSection() {
  const { config } = useConfig();
  const ordered = [...config.formats].sort((a, b) => {
    const ia = FORMAT_ORDER.indexOf(a.format_id);
    const ib = FORMAT_ORDER.indexOf(b.format_id);
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
  });

  return (
    <section id="formats" className="relative scroll-mt-20 py-16 sm:py-24">
      <div className="mx-auto max-w-6xl px-5 sm:px-8">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div className="max-w-2xl">
            <p className="kicker text-accent">
              <span className="h-px w-7 bg-accent" aria-hidden="true" />
              Formats pris en charge
            </p>
            <h2 className="mt-3 font-display text-4xl font-semibold tracking-tight text-ink sm:text-5xl">
              Un moteur natif par format.
            </h2>
          </div>
          <p className="max-w-sm text-sm leading-relaxed text-muted">
            Le fichier français est téléchargé dans le même format que la source, avec
            l&apos;extension d&apos;origine conservée (ex. <code className="rounded bg-card px-1.5 py-0.5 font-mono text-[11px]">roman.epub</code>{" "}
            → <code className="rounded bg-card px-1.5 py-0.5 font-mono text-[11px]">roman.fr.epub</code>).
          </p>
        </div>

        <div className="mt-10 grid gap-px overflow-hidden rounded-2xl border border-line bg-line sm:grid-cols-2 lg:grid-cols-4">
          {ordered.map((format) => (
            <article key={format.format_id} className="flex flex-col bg-card p-5 sm:p-6">
              <div className="flex items-start justify-between gap-2">
                <h3 className="font-display text-[1.3rem] font-semibold leading-tight text-ink">
                  {format.label}
                </h3>
                <span className="mt-0.5 shrink-0 rounded-md bg-ink px-2 py-1 font-mono text-[10px] font-bold uppercase tracking-wider text-cream">
                  {format.extensions[0].replace(".", "")}
                </span>
              </div>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {format.extensions.map((ext) => (
                  <span key={ext} className="font-mono text-[10.5px] text-muted">
                    {ext}
                  </span>
                ))}
              </div>
              <p className="mt-3 text-[13px] leading-relaxed text-ink-soft">{format.description}</p>
              <p className="mt-auto flex items-start gap-2 border-t border-line/80 pt-3 text-[11.5px] font-medium leading-relaxed text-sage">
                <IconCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                {format.preservation}
              </p>
            </article>
          ))}
        </div>

        <p className="mt-4 text-xs leading-relaxed text-muted">
          Toute autre extension est refusée dès le téléversement (HTTP 415), sans créer de tâche.
          Les PDF composés uniquement d&apos;images scannées passent par l&apos;OCR Tesseract
          lorsqu&apos;il est installé sur le serveur ; sinon la tâche s&apos;arrête avec un message
          explicite plutôt que de livrer un fichier vide.
        </p>
      </div>
    </section>
  );
}
