import { IconArrowDown } from "./icons";
import { ProofSheet } from "./ProofSheet";

const STATS = [
  { value: "8", label: "formats natifs pris en charge" },
  { value: "100 %", label: "du texte contrôlé au réassemblage" },
  { value: "0", label: "plafond de mots, de pages ou de taille" },
];

export function Hero() {
  return (
    <section className="relative overflow-hidden" aria-labelledby="hero-title">
      <div className="mx-auto grid max-w-6xl gap-14 px-5 pb-16 pt-14 sm:px-8 lg:grid-cols-[1.08fr_0.92fr] lg:items-center lg:pb-24 lg:pt-20">
        <div className="animate-rise">
          <p className="kicker text-accent">
            <span className="h-px w-8 bg-accent" aria-hidden="true" />
            Traduction fidèle · vers le français
          </p>

          <h1
            id="hero-title"
            className="mt-6 font-display text-[2.9rem] font-semibold leading-[0.98] tracking-[-0.03em] text-ink sm:text-6xl lg:text-[4.35rem]"
          >
            Chaque mot traduit.
            <span className="mt-1.5 block font-light italic text-ink/90">
              Chaque page{" "}
              <span className="relative inline-block text-accent">
                intacte.
                <svg
                  viewBox="0 0 220 16"
                  className="absolute -bottom-2 left-0 h-3 w-full text-accent/75"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2.4"
                  strokeLinecap="round"
                  aria-hidden="true"
                  preserveAspectRatio="none"
                >
                  <path d="M4 11 C 46 4, 96 13, 138 7 S 196 4, 216 9" />
                </svg>
              </span>
            </span>
          </h1>

          <p className="mt-8 max-w-xl text-[1.04rem] leading-relaxed text-ink-soft">
            Déposez un <strong className="font-semibold text-ink">EPUB</strong>, un{" "}
            <strong className="font-semibold text-ink">PDF</strong>, un{" "}
            <strong className="font-semibold text-ink">DOCX</strong> ou tout autre document :
            vous récupérez une traduction française <strong className="font-semibold text-ink">intégrale</strong>,
            dans son format et sa mise en page d&apos;origine. Aucun paragraphe oublié, aucune
            image régénérée, aucun plafond de mots.
          </p>

          <div className="mt-9 flex flex-wrap items-center gap-3">
            <a href="#atelier" className="btn btn-primary">
              Déposer un document
              <IconArrowDown className="h-4 w-4" />
            </a>
            <a href="#protocole" className="btn btn-ghost">
              Lire le protocole de fidélité
            </a>
          </div>

          <dl className="mt-11 grid max-w-lg grid-cols-3 gap-5 border-t border-line pt-6">
            {STATS.map((stat) => (
              <div key={stat.label}>
                <dt className="font-display text-[2rem] font-semibold leading-none text-ink">
                  {stat.value}
                </dt>
                <dd className="mt-2 text-xs leading-snug text-muted">{stat.label}</dd>
              </div>
            ))}
          </dl>
        </div>

        <ProofSheet />
      </div>
    </section>
  );
}
