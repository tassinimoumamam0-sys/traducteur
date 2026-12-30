import { IconCheck, IconImage, IconLock } from "./icons";

/**
 * Feuille d'épreuve éditoriale : illustration statique du contrat de fidélité
 * (source → français, image scellée, aucune omission).
 */
export function ProofSheet() {
  return (
    <div className="relative mx-auto w-full max-w-[470px] animate-rise px-3 pb-12 pt-6 sm:px-6 lg:mr-0">
      {/* Feuille de derrière, légèrement décalée */}
      <div
        aria-hidden="true"
        className="absolute inset-x-6 bottom-8 top-10 -rotate-[2.2deg] rounded-[6px] border border-line bg-paper-deep/80 shadow-card"
      />
      <div
        aria-hidden="true"
        className="absolute inset-x-9 bottom-10 top-14 rotate-[3deg] rounded-[6px] border border-line/70 bg-paper-deep/50"
      />

      <figure className="relative rotate-[1.1deg] rounded-[6px] border border-line bg-card p-6 shadow-sheet transition-transform duration-300 hover:rotate-[0.4deg] sm:p-8">
        {/* En-tête de feuille */}
        <div className="flex items-start justify-between gap-4 border-b border-ink/80 pb-3">
          <div>
            <p className="text-[9.5px] font-bold uppercase tracking-[0.24em] text-muted">
              Feuille d&apos;épreuve · Chapitre IV
            </p>
            <figcaption className="mt-1 font-display text-[17px] font-semibold italic text-ink">
              Le phare de Kerlouan
            </figcaption>
          </div>
          <span className="mt-0.5 shrink-0 rounded-full border border-line px-2 py-0.5 font-mono text-[10px] text-muted">
            N° 01
          </span>
        </div>

        {/* Source */}
        <div className="mt-5">
          <p className="text-[9.5px] font-bold uppercase tracking-[0.2em] text-muted">
            Source · anglais
          </p>
          <p className="mt-1.5 font-display text-[15px] italic leading-snug text-muted">
            &ldquo;The lighthouse had not spoken for years. Its lamp, sealed in salt, waited for
            the tide.&rdquo;
          </p>
        </div>

        {/* Filet de traduction */}
        <div className="my-4 flex items-center gap-3" aria-hidden="true">
          <span className="dotted-rule flex-1" />
          <span className="text-[9.5px] font-extrabold uppercase tracking-[0.22em] text-accent">
            traduit
          </span>
          <span className="dotted-rule flex-1" />
        </div>

        {/* Français */}
        <p className="font-display text-[1.38rem] leading-[1.34] text-ink">
          « Le phare n&apos;avait plus parlé depuis des années. Sa lampe, scellée dans le sel,
          attendait la marée. »
        </p>

        {/* Média scellé */}
        <div className="mt-6 flex items-center gap-3 rounded-xl border border-line bg-paper/60 p-3">
          <div className="grid h-12 w-12 shrink-0 place-items-center rounded-lg border border-line-strong bg-[repeating-linear-gradient(135deg,#e7dfcf_0_6px,#f8f3e9_6px_12px)] text-ink/70">
            <IconImage className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <p className="flex items-center gap-1.5 text-[9.5px] font-bold uppercase tracking-[0.16em] text-sage">
              <IconLock className="h-3 w-3" /> Média scellé
            </p>
            <p className="mt-0.5 text-xs leading-snug text-ink-soft/85">
              Octets, dimensions et placement inchangés — empreinte SHA-256 vérifiée avant et
              après.
            </p>
          </div>
        </div>

        {/* Pied de feuille */}
        <ul className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-line pt-3 text-[10.5px] font-semibold text-ink-soft">
          {["0 omission", "0 image régénérée", "∞ mots acceptés"].map((item) => (
            <li key={item} className="flex items-center gap-1.5">
              <IconCheck className="h-3 w-3 text-accent" />
              {item}
            </li>
          ))}
        </ul>

        {/* Tampon */}
        <div
          className="absolute -right-4 -top-6 grid h-[88px] w-[88px] -rotate-[10deg] place-items-center rounded-full border-[2.5px] border-accent bg-card/95 text-accent shadow-[0_12px_22px_-14px_rgba(28,26,22,0.55)] sm:-right-7"
          aria-hidden="true"
        >
          <div className="grid h-[72px] w-[72px] place-items-center rounded-full border border-dashed border-accent/70 text-center leading-none">
            <div>
              <span className="block font-display text-[22px] font-bold">100 %</span>
              <span className="mt-1 block text-[8px] font-extrabold uppercase tracking-[0.2em]">
                traduit
              </span>
            </div>
          </div>
        </div>
      </figure>

      {/* Annotation manuscrite */}
      <div
        className="pointer-events-none absolute -bottom-1 left-0 hidden -rotate-[3deg] items-end gap-1 sm:flex"
        aria-hidden="true"
      >
        <div>
          <p className="font-display text-[15px] italic text-accent">Rien n&apos;est laissé de côté.</p>
          <svg
            viewBox="0 0 84 40"
            className="ml-24 mt-1 h-8 w-20 text-accent"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M3 33 C 20 37, 50 30, 72 7" />
            <path d="M61 7 L 73 5 L 71 17" />
          </svg>
        </div>
      </div>
    </div>
  );
}
