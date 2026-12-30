"use client";

import type { ReactNode } from "react";

import type { AppConfig } from "@/lib/types";
import { LANGUAGES } from "@/lib/labels";
import { IconLock, IconPlus, IconX } from "./icons";

export interface GlossaryRow {
  id: number;
  source: string;
  target: string;
}

interface Props {
  config: AppConfig;
  provider: string;
  onProviderChange: (value: string) => void;
  sourceLang: string;
  onSourceLangChange: (value: string) => void;
  preserveNames: boolean;
  onPreserveNamesChange: (value: boolean) => void;
  preserveCodes: boolean;
  onPreserveCodesChange: (value: boolean) => void;
  glossary: GlossaryRow[];
  onAddGlossaryRow: () => void;
  onUpdateGlossaryRow: (id: number, field: "source" | "target", value: string) => void;
  onRemoveGlossaryRow: (id: number) => void;
  disabled?: boolean;
}

function Tag({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "accent" | "sage" | "ochre" }) {
  const tones: Record<string, string> = {
    neutral: "border-line-strong/70 text-ink-soft",
    accent: "border-accent/35 bg-accent-tint/60 text-accent-deep",
    sage: "border-sage/30 bg-sage-tint/70 text-sage",
    ochre: "border-ochre/35 bg-ochre-tint/70 text-ochre",
  };
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.12em] ${tones[tone]}`}
    >
      {children}
    </span>
  );
}

function ToggleRow({
  label,
  description,
  checked,
  onChange,
  disabled,
}: {
  label: string;
  description: string;
  checked: boolean;
  onChange: (value: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <div className="flex items-start justify-between gap-4 py-3">
      <div className="min-w-0">
        <p className="text-sm font-semibold text-ink">{label}</p>
        <p className="mt-0.5 text-xs leading-relaxed text-muted">{description}</p>
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={`relative mt-0.5 inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors duration-200 disabled:opacity-50 ${
          checked ? "border-ink bg-ink" : "border-line-strong bg-paper-deep"
        }`}
      >
        <span
          aria-hidden="true"
          className={`inline-block h-[18px] w-[18px] rounded-full bg-cream shadow-sm transition-transform duration-200 ${
            checked ? "translate-x-[22px]" : "translate-x-[2px]"
          }`}
        />
      </button>
    </div>
  );
}

export function OptionsPanel({
  config,
  provider,
  onProviderChange,
  sourceLang,
  onSourceLangChange,
  preserveNames,
  onPreserveNamesChange,
  preserveCodes,
  onPreserveCodesChange,
  glossary,
  onAddGlossaryRow,
  onUpdateGlossaryRow,
  onRemoveGlossaryRow,
  disabled = false,
}: Props) {
  const selected = config.providers.find((item) => item.id === provider) ?? null;
  const autoResolved =
    config.auto_order
      .map((id) => config.providers.find((item) => item.id === id))
      .find((item) => item?.available) ?? config.providers.find((item) => item.id === "demo") ?? null;
  const effective = provider === "auto" ? autoResolved : selected;

  let hint: string;
  if (provider === "auto") {
    hint = effective
      ? `Sélection automatique : ${effective.label}. Les autres moteurs configurés prennent le relais s'il devient indisponible.`
      : "Choisit le premier moteur disponible côté serveur, puis le mode démonstration.";
  } else if (selected) {
    hint = selected.description;
  } else {
    hint = "Fournisseur inconnu de ce serveur : choisissez « Automatique ».";
  }

  return (
    <div className="flex h-full flex-col gap-6">
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="font-display text-[1.45rem] font-semibold leading-none text-ink">Options</h3>
        <span className="text-[10px] font-bold uppercase tracking-[0.18em] text-muted">
          Cible · Français
        </span>
      </div>

      {/* Moteur */}
      <div>
        <label htmlFor="tff-provider" className="field-label">
          <span>Moteur de traduction</span>
        </label>
        <select
          id="tff-provider"
          className="field-input"
          value={provider}
          disabled={disabled}
          onChange={(event) => onProviderChange(event.target.value)}
        >
          <option value="auto">Automatique — meilleur moteur disponible</option>
          {config.providers.map((item) => {
            const unavailable = !item.available && item.id !== "demo";
            return (
              <option key={item.id} value={item.id} disabled={unavailable}>
                {item.label}
                {unavailable ? " — indisponible" : ""}
              </option>
            );
          })}
        </select>
        <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
          {provider === "auto" ? (
            <Tag tone="neutral">Sélection auto</Tag>
          ) : (
            <>
              {effective?.is_demo && <Tag tone="ochre">Mode démo</Tag>}
              {effective?.is_local && <Tag tone="sage">Local</Tag>}
              {effective?.requires_key && <Tag tone="accent">Clé côté serveur</Tag>}
              {effective && (
                <Tag tone={effective.available ? "sage" : "accent"}>
                  {effective.available ? "Disponible" : "Indisponible"}
                </Tag>
              )}
            </>
          )}
        </div>
        <p className="mt-2 text-xs leading-relaxed text-muted">
          {hint}
          {provider !== "auto" && selected && !selected.available && (
            <span className="mt-1 block font-medium text-accent-deep">
              {selected.detail || "Vérifiez la configuration côté serveur."}
            </span>
          )}
          {provider === "auto" && effective?.is_demo && (
            <span className="mt-1 block font-medium text-ochre">
              Aucun moteur réel n&apos;est disponible : la tâche utilisera le lexique de démonstration.
            </span>
          )}
        </p>
      </div>

      {/* Langues */}
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label htmlFor="tff-source-lang" className="field-label">
            <span>Langue source</span>
          </label>
          <select
            id="tff-source-lang"
            className="field-input"
            value={sourceLang}
            disabled={disabled}
            onChange={(event) => onSourceLangChange(event.target.value)}
          >
            {LANGUAGES.map((language) => (
              <option key={language.value} value={language.value}>
                {language.label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <span className="field-label">
            <span>Langue cible</span>
          </span>
          <div className="field-input flex items-center justify-between bg-paper text-ink-soft">
            <span>Français</span>
            <span className="text-[10px] font-bold uppercase tracking-[0.14em] text-muted">fixe</span>
          </div>
        </div>
      </div>

      {/* Protections */}
      <div className="border-t border-line/80">
        <div className="divide-y divide-line/60">
          <ToggleRow
            label="Protéger les noms propres"
            description="Noms de personnes, lieux, marques et acronymes restent tels quels."
            checked={preserveNames}
            onChange={onPreserveNamesChange}
            disabled={disabled}
          />
          <ToggleRow
            label="Protéger les codes"
            description="URL, adresses e-mail, chemins, références et codes techniques."
            checked={preserveCodes}
            onChange={onPreserveCodesChange}
            disabled={disabled}
          />
        </div>
      </div>

      {/* Glossaire */}
      <div className="border-t border-line/80 pt-5">
        <div className="mb-2.5 flex items-center justify-between gap-3">
          <span className="field-label !mb-0">
            <span>Glossaire</span>
            {glossary.length > 0 && <span className="text-ink-soft">{glossary.length}</span>}
          </span>
          <button
            type="button"
            onClick={onAddGlossaryRow}
            disabled={disabled}
            className="btn-quiet text-xs"
          >
            <IconPlus className="h-3.5 w-3.5" />
            Ajouter un terme
          </button>
        </div>

        {glossary.length === 0 ? (
          <p className="text-xs leading-relaxed text-muted">
            Aucun terme imposé. Ajoutez des paires « terme source → traduction imposée » pour les
            appliquer partout dans le document.
          </p>
        ) : (
          <div className="space-y-2">
            {glossary.map((row, index) => (
              <div
                key={row.id}
                className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] items-center gap-2"
              >
                <input
                  className="field-input"
                  placeholder={`terme source ${index + 1}`}
                  aria-label={`Terme source ${index + 1}`}
                  value={row.source}
                  disabled={disabled}
                  onChange={(event) => onUpdateGlossaryRow(row.id, "source", event.target.value)}
                />
                <input
                  className="field-input"
                  placeholder="traduction imposée"
                  aria-label={`Traduction imposée pour le terme ${index + 1}`}
                  value={row.target}
                  disabled={disabled}
                  onChange={(event) => onUpdateGlossaryRow(row.id, "target", event.target.value)}
                />
                <button
                  type="button"
                  onClick={() => onRemoveGlossaryRow(row.id)}
                  disabled={disabled}
                  aria-label={`Retirer le terme ${index + 1}`}
                  title="Retirer ce terme"
                  className="btn-quiet !p-2"
                >
                  <IconX className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="mt-auto flex items-start gap-2.5 rounded-xl border border-line/80 bg-paper/70 p-3">
        <IconLock className="mt-0.5 h-4 w-4 shrink-0 text-ink-soft" />
        <p className="text-[11px] leading-relaxed text-muted">
          {config.privacy}
        </p>
      </div>
    </div>
  );
}
