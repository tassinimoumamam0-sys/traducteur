"use client";

import { API_BASE, docsUrl } from "@/lib/api";

export function SiteFooter() {
  return (
    <footer className="border-t border-line bg-paper/70">
      <div className="mx-auto flex max-w-6xl flex-col gap-6 px-5 py-10 sm:px-8 md:flex-row md:items-center md:justify-between">
        <div className="flex items-center gap-3">
          <span className="grid h-9 w-9 place-items-center rounded-[10px] bg-ink font-display text-[18px] font-semibold italic leading-none text-cream">
            Tf
          </span>
          <div>
            <p className="font-display text-[17px] font-semibold leading-tight text-ink">
              Traducteur Fidèle FR
            </p>
            <p className="mt-0.5 text-xs text-muted">
              Chaque mot traduit, chaque page intacte.
            </p>
          </div>
        </div>

        <nav className="flex flex-wrap items-center gap-x-6 gap-y-2 text-xs font-semibold text-ink-soft" aria-label="Liens de pied de page">
          <a href="#atelier" className="transition-colors hover:text-accent">L&apos;atelier</a>
          <a href="#protocole" className="transition-colors hover:text-accent">Protocole</a>
          <a href="#formats" className="transition-colors hover:text-accent">Formats</a>
          <a href="#transparence" className="transition-colors hover:text-accent">Transparence</a>
          <a
            href={docsUrl()}
            target="_blank"
            rel="noreferrer"
            className="transition-colors hover:text-accent"
          >
            API
          </a>
        </nav>

        <p className="max-w-xs text-[11px] leading-relaxed text-muted md:text-right">
          Gratuit, sans plafond applicatif · aucune télémétrie · serveur {API_BASE.replace(/^https?:\/\//, "")}
        </p>
      </div>
    </footer>
  );
}
