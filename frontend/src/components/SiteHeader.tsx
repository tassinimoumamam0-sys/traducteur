"use client";

import { API_BASE } from "@/lib/api";
import { useConfig } from "./ConfigProvider";

const NAV_LINKS = [
  { href: "#atelier", label: "L'atelier" },
  { href: "#protocole", label: "Protocole" },
  { href: "#formats", label: "Formats" },
  { href: "#transparence", label: "Transparence" },
];

export function SiteHeader() {
  const { online, refresh } = useConfig();

  const statusLabel = online === null ? "Connexion…" : online ? "API en ligne" : "API hors ligne";
  const dotClass =
    online === null ? "bg-line-strong" : online ? "bg-sage" : "bg-accent live-dot";

  return (
    <header className="sticky top-0 z-50 border-b border-line/80 bg-paper/85 backdrop-blur-md">
      <div className="mx-auto flex h-[68px] max-w-6xl items-center justify-between gap-4 px-5 sm:px-8">
        <a href="#top" className="group flex items-center gap-3" aria-label="Traducteur Fidèle FR — haut de page">
          <span className="grid h-9 w-9 place-items-center rounded-[10px] bg-accent font-display text-[19px] font-semibold italic leading-none text-cream shadow-[0_8px_16px_-8px_rgba(200,69,44,0.9)] transition-transform duration-200 group-hover:-rotate-6">
            Tf
          </span>
          <span className="flex flex-col leading-none">
            <span className="font-display text-[19px] font-semibold tracking-tight text-ink">
              Traducteur Fidèle
            </span>
            <span className="mt-1 text-[9.5px] font-bold uppercase tracking-[0.24em] text-muted">
              vers le français
            </span>
          </span>
        </a>

        <nav className="hidden items-center gap-7 md:flex" aria-label="Navigation principale">
          {NAV_LINKS.map((link) => (
            <a
              key={link.href}
              href={link.href}
              className="relative text-[13px] font-semibold text-ink-soft transition-colors hover:text-ink after:absolute after:-bottom-1.5 after:left-0 after:h-[2px] after:w-0 after:bg-accent after:transition-all after:duration-200 hover:after:w-full"
            >
              {link.label}
            </a>
          ))}
        </nav>

        <button
          type="button"
          onClick={refresh}
          title={`Actualiser l'état de l'API (${API_BASE})`}
          className="inline-flex items-center gap-2 rounded-full border border-line bg-card/80 px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.12em] text-ink-soft transition-colors hover:border-line-strong"
        >
          <span className={`h-2 w-2 rounded-full ${dotClass}`} aria-hidden="true" />
          {statusLabel}
        </button>
      </div>
    </header>
  );
}
