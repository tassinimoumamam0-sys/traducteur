import { IconArrowDown } from "./icons";

const STEPS = [
  {
    number: "01",
    title: "Extraire sans rien perdre",
    body: "Le document est ouvert avec son moteur natif (ZIP/XHTML pour l'EPUB, XML OOXML pour le DOCX, OpenDocument pour l'ODT, PyMuPDF pour le PDF…). Chaque bloc de texte est indexé dans un journal de segments ; les images, styles, polices et scripts ne sont jamais recopiés dans le flux de traduction.",
    proof: "segments.jsonl — un identifiant et un emplacement par bloc",
  },
  {
    number: "02",
    title: "Découper en lots bornés",
    body: "Les segments sont regroupés en lots de taille maîtrisée, sans jamais mélanger deux pages ni deux chapitres. Le texte découpé reste invariant : la concaténation des fragments et de leurs séparateurs redonne exactement le texte d'origine, octet pour octet.",
    proof: "chunks.jsonl + offsets — mémoire constante, même pour un livre entier",
  },
  {
    number: "03",
    title: "Traduire avec filet de sécurité",
    body: "Les noms propres, URL, e-mails, codes et termes du glossaire sont remplacés par des jetons déterministes avant l'envoi, puis contrôlés et restaurés au retour. Erreur passagère, délai dépassé, réponse partielle ou jeton perdu ? Le lot est rejoué, puis scindé en sous-lots si nécessaire. Chaque lot réussi est mis en cache atomiquement sur disque.",
    proof: "work/translated/chunk-XXXXXX.json — reprise sans retraduire",
  },
  {
    number: "04",
    title: "Reconstruire et vérifier",
    body: "La traduction est répartie dans les runs, spans et blocs d'origine (styles, couleurs, tableaux, en-têtes et notes conservés), puis le fichier est réécrit dans son format d'origine. Un rapport d'intégrité compare les empreintes SHA-256 des images et ressources : au moindre écart, le fichier n'est pas publié.",
    proof: "rapport d'intégrité — images, ressources, dimensions, couverture",
  },
];

export function ProtocolSection() {
  return (
    <section id="protocole" className="relative scroll-mt-20 border-y border-line/80 bg-card/55 py-16 sm:py-24">
      <div className="mx-auto max-w-6xl px-5 sm:px-8">
        <div className="max-w-2xl">
          <p className="kicker text-accent">
            <span className="h-px w-7 bg-accent" aria-hidden="true" />
            Le protocole de fidélité
          </p>
          <h2 className="mt-3 font-display text-4xl font-semibold tracking-tight text-ink sm:text-5xl">
            Quatre garanties, <span className="italic font-light">vérifiées</span> à chaque document.
          </h2>
          <p className="mt-5 text-[15px] leading-relaxed text-ink-soft">
            La fidélité n&apos;est pas une promesse affichée en pied de page : c&apos;est une suite
            de contrôles bloquants. Si un seul bloc de texte, un jeton protégé ou une image
            n&apos;est pas conforme, la tâche échoue explicitement plutôt que de livrer un fichier
            amputé.
          </p>
        </div>

        <div className="mt-12 grid gap-x-8 gap-y-10 sm:grid-cols-2">
          {STEPS.map((step) => (
            <article key={step.number} className="flex gap-5 border-t-2 border-ink pt-5 sm:gap-6">
              <span
                className="shrink-0 font-display text-[2.6rem] font-semibold leading-none text-accent"
                aria-hidden="true"
              >
                {step.number}
              </span>
              <div className="min-w-0">
                <h3 className="font-display text-[1.45rem] font-semibold leading-snug text-ink">
                  {step.title}
                </h3>
                <p className="mt-2.5 text-sm leading-relaxed text-ink-soft">{step.body}</p>
                <p className="mt-4 flex items-start gap-2 font-mono text-[11px] leading-relaxed text-muted">
                  <span className="mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full bg-accent" aria-hidden="true" />
                  {step.proof}
                </p>
              </div>
            </article>
          ))}
        </div>

        <div className="mt-14 flex flex-col items-start justify-between gap-4 rounded-2xl border border-line bg-card px-5 py-5 shadow-card sm:flex-row sm:items-center sm:px-7">
          <p className="max-w-2xl text-sm leading-relaxed text-ink-soft">
            <strong className="font-semibold text-ink">Un doute sur un document ?</strong> Déposez-le :
            si le moindre contrôle échoue, le message d&apos;erreur indique précisément le lot, le
            code ou la ressource en cause.
          </p>
          <a href="#atelier" className="btn btn-ink btn-sm shrink-0">
            Tester un document
            <IconArrowDown className="h-3.5 w-3.5" />
          </a>
        </div>
      </div>
    </section>
  );
}
