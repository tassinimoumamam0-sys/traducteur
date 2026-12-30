"use client";

import { API_BASE, docsUrl } from "@/lib/api";
import { useConfig } from "./ConfigProvider";
import { IconCheck, IconLock } from "./icons";

const PROMISES = [
  {
    title: "Aucun plafond applicatif",
    body: "Ni mots, ni pages, ni nombre de fichiers, ni taille de fichier. Seules les limites de votre hébergement ou du fournisseur choisi s'appliquent, et elles sont toujours signalées.",
  },
  {
    title: "100 % du texte, contrôlé",
    body: "Chaque bloc extrait est traduit puis vérifié au réassemblage. Un bloc manquant, vide ou un jeton protégé altéré fait échouer la tâche : aucun fichier partiel n'est publié.",
  },
  {
    title: "Images et médias scellés",
    body: "Les images ne sont jamais régénérées ni recompressées. Leur empreinte SHA-256, leurs dimensions et leur placement sont comparés avant et après reconstruction.",
  },
  {
    title: "RAM maîtrisée, sans mur",
    body: "Le document est traité en flux et par lots bornés (CHUNK_MAX_CHARS), avec un cache disque par lot. Un livre de plusieurs centaines de pages n'est jamais chargé d'un seul bloc en mémoire.",
  },
  {
    title: "Clés et fichiers côté serveur",
    body: "Les clés API vivent dans l'environnement du serveur et ne sont jamais renvoyées par l'API. Le navigateur n'envoie que le document et les options ; aucune télémétrie, aucun CDN tiers.",
  },
  {
    title: "Gratuit et auto-hébergeable",
    body: "L'application tourne chez vous : Ollama ou LibreTranslate en local ne coûtent rien par caractère ; OpenAI, DeepL ou un endpoint compatible restent facultatifs, avec votre propre clé (BYOK).",
  },
];

const KNOWN_LIMITS = [
  "PDF : le texte français est réinséré dans les zones d'origine avec ajustement de police ; les mises en page très denses (colonnes multiples, tableaux complexes, texte incrusté dans une image) peuvent déplacer un bloc.",
  "OCR : les PDF composés uniquement d'images scannées nécessitent Tesseract et le paquet de langue installés sur le serveur.",
  "Qualité linguistique : la fidélité de structure est garantie par l'application ; le rendu dépend du fournisseur choisi. Le mode démonstration n'est pas un traducteur professionnel.",
];

export function TransparencySection() {
  const { config } = useConfig();

  return (
    <section
      id="transparence"
      className="relative scroll-mt-20 overflow-hidden bg-night py-16 text-cream sm:py-24"
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 opacity-70"
        style={{
          backgroundImage:
            "radial-gradient(760px 420px at 4% 0%, rgba(200,69,44,0.22), transparent 62%), radial-gradient(700px 400px at 98% 100%, rgba(63,106,84,0.28), transparent 60%)",
        }}
      />
      <div className="relative mx-auto max-w-6xl px-5 sm:px-8">
        <div className="max-w-2xl">
          <p className="kicker text-[#f0957e]">
            <span className="h-px w-7 bg-[#f0957e]" aria-hidden="true" />
            Transparence
          </p>
          <h2 className="mt-3 font-display text-4xl font-semibold tracking-tight text-cream sm:text-5xl">
            Où passe votre texte, <span className="font-light italic text-cream/85">et ce que nous ne cachons pas.</span>
          </h2>
          <p className="mt-5 text-[15px] leading-relaxed text-cream/70">
            L&apos;application est gratuite et ouverte : elle ne revend rien, n&apos;ajoute aucune
            limite cachée et n&apos;appelle que le moteur de traduction que vous avez configuré.
            Voici précisément ce qui se passe côté serveur.
          </p>
        </div>

        <div className="mt-12 grid gap-10 lg:grid-cols-[minmax(0,0.92fr)_minmax(0,1.08fr)] lg:gap-14">
          {/* Fournisseurs */}
          <div>
            <div className="flex items-baseline justify-between gap-3 border-b border-cream/15 pb-3">
              <h3 className="font-display text-2xl font-semibold text-cream">
                Moteurs configurables
              </h3>
              <span className="text-[10px] font-bold uppercase tracking-[0.18em] text-cream/45">
                Côté serveur uniquement
              </span>
            </div>

            <ul className="mt-4 space-y-3">
              {config.providers.map((provider) => (
                <li
                  key={provider.id}
                  className="rounded-2xl border border-cream/12 bg-cream/[0.045] p-4 transition-colors hover:border-cream/25 sm:p-5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="flex items-center gap-2.5 font-display text-[1.12rem] font-semibold leading-tight text-cream">
                      <span
                        className={`h-2 w-2 shrink-0 rounded-full ${
                          provider.available ? "bg-[#7fb89a]" : "bg-cream/25"
                        }`}
                        aria-hidden="true"
                      />
                      {provider.label}
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {provider.is_demo && (
                        <span className="rounded-full border border-[#e0a36a]/45 px-2 py-0.5 text-[9.5px] font-bold uppercase tracking-[0.12em] text-[#f0b982]">
                          démo
                        </span>
                      )}
                      {provider.is_local && (
                        <span className="rounded-full border border-[#7fb89a]/40 px-2 py-0.5 text-[9.5px] font-bold uppercase tracking-[0.12em] text-[#a8d4bd]">
                          local
                        </span>
                      )}
                      {provider.requires_key && (
                        <span className="rounded-full border border-cream/25 px-2 py-0.5 text-[9.5px] font-bold uppercase tracking-[0.12em] text-cream/70">
                          clé serveur
                        </span>
                      )}
                    </div>
                  </div>
                  <p className="mt-2 text-[13px] leading-relaxed text-cream/65">
                    {provider.description}
                  </p>
                  <p className="mt-2 font-mono text-[11px] leading-relaxed text-cream/45">
                    {provider.available ? "Prêt" : "Non disponible"} — {provider.detail}
                  </p>
                </li>
              ))}
            </ul>

            <div className="mt-4 rounded-2xl border border-[#e0714f]/35 bg-[#c8452c]/10 p-4 sm:p-5">
              <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-[#f0a48e]">
                À propos du mode démonstration
              </p>
              <p className="mt-2 text-[13px] leading-relaxed text-cream/75">
                Si aucun moteur réel n&apos;est configuré, la tâche bascule sur le fournisseur
                « démo » : un lexique anglais-français hors-ligne. Chaque tâche concernée porte un
                avertissement explicite et le résultat reste marqué comme non professionnel.
              </p>
            </div>
          </div>

          {/* Engagements */}
          <div>
            <div className="flex items-baseline justify-between gap-3 border-b border-cream/15 pb-3">
              <h3 className="font-display text-2xl font-semibold text-cream">
                Nos engagements, noir sur blanc
              </h3>
              <span className="hidden items-center gap-1.5 text-[10px] font-bold uppercase tracking-[0.18em] text-cream/45 sm:inline-flex">
                <IconLock className="h-3 w-3" /> {config.version}
              </span>
            </div>

            <ul className="mt-2 grid gap-x-8 sm:grid-cols-2">
              {PROMISES.map((promise) => (
                <li key={promise.title} className="border-b border-cream/10 py-4">
                  <p className="flex items-start gap-2.5 text-[15px] font-semibold text-cream">
                    <span className="mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-full bg-[#7fb89a] text-night">
                      <IconCheck className="h-2.5 w-2.5" />
                    </span>
                    {promise.title}
                  </p>
                  <p className="mt-1.5 pl-[26px] text-[13px] leading-relaxed text-cream/65">
                    {promise.body}
                  </p>
                </li>
              ))}
            </ul>

            <div className="mt-6 rounded-2xl border border-cream/15 bg-cream/[0.04] p-5">
              <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-[#f0b982]">
                Limites connues, dites franchement
              </p>
              <ul className="mt-3 space-y-2.5">
                {KNOWN_LIMITS.map((limit) => (
                  <li key={limit} className="flex gap-2.5 text-[13px] leading-relaxed text-cream/70">
                    <span className="mt-[9px] h-1 w-1 shrink-0 rounded-full bg-cream/40" aria-hidden="true" />
                    <span>{limit}</span>
                  </li>
                ))}
              </ul>
            </div>

            <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-2 text-[11px] text-cream/45">
              <a
                href={docsUrl()}
                target="_blank"
                rel="noreferrer"
                className="font-semibold text-cream/75 underline decoration-[#f0957e]/60 decoration-2 underline-offset-4 transition-colors hover:text-cream"
              >
                Documentation de l&apos;API (Swagger)
              </a>
              <span className="font-mono">API · {API_BASE}</span>
              <span>Version {config.version}</span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
