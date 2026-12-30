"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { fetchConfig } from "@/lib/api";
import type { AppConfig } from "@/lib/types";

/**
 * Configuration de secours : l'interface reste lisible et éditoriale même si
 * l'API n'est pas encore démarrée. Dès qu'elle répond, la configuration réelle
 * (fournisseurs disponibles, formats, réglages publics) remplace ces valeurs.
 */
const FALLBACK_CONFIG: AppConfig = {
  app_name: "Traducteur Fidèle FR",
  version: "1.0.0",
  formats: [
    {
      format_id: "pdf",
      label: "PDF",
      description: "Document .pdf : extraction par page, OCR si page scannée, réinjection fidèle.",
      extensions: [".pdf"],
      media_type: "application/pdf",
      preservation: "Images, dimensions de pages et positions des blocs conservées",
    },
    {
      format_id: "docx",
      label: "Word (DOCX)",
      description: "Document .docx : paragraphes, tableaux, en-têtes, pieds de page et notes.",
      extensions: [".docx"],
      media_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      preservation: "Styles, polices, couleurs, images et structure OOXML inchangés",
    },
    {
      format_id: "epub",
      label: "EPUB",
      description: "Livre numérique .epub (EPUB 2/3) : chapitres XHTML, OPF, NCX, CSS et médias.",
      extensions: [".epub"],
      media_type: "application/epub+zip",
      preservation: "Images, CSS, polices et structure du livre strictement inchangés",
    },
    {
      format_id: "odt",
      label: "OpenDocument (ODT)",
      description: "Document .odt (LibreOffice Writer) : texte, tableaux, en-têtes et pieds de page.",
      extensions: [".odt"],
      media_type: "application/vnd.oasis.opendocument.text",
      preservation: "Styles, images, champs et structure ODF inchangés",
    },
    {
      format_id: "rtf",
      label: "RTF",
      description: "Document .rtf : contrôles de style, tableaux et images \\pict conservés.",
      extensions: [".rtf"],
      media_type: "application/rtf",
      preservation: "Mots de contrôle RTF et données d'images strictement inchangés",
    },
    {
      format_id: "html",
      label: "HTML",
      description: "Page ou fragment .html/.htm : balises, scripts, styles et images conservés.",
      extensions: [".html", ".htm"],
      media_type: "text/html; charset=utf-8",
      preservation: "Structure HTML, script/style et chemins d'images inchangés",
    },
    {
      format_id: "md",
      label: "Markdown",
      description: "Fichier .md : titres, listes, tableaux, liens et blocs de code préservés.",
      extensions: [".md", ".markdown"],
      media_type: "text/markdown; charset=utf-8",
      preservation: "Syntaxe Markdown, blocs de code, URLs et images inchangés",
    },
    {
      format_id: "txt",
      label: "Texte brut",
      description: "Fichier .txt, encodage d'origine préservé (UTF-8, UTF-16, cp1252…).",
      extensions: [".txt"],
      media_type: "text/plain; charset=utf-8",
      preservation: "Lignes, espaces et encodage d'origine conservés",
    },
  ],
  supported_extensions: [".docx", ".epub", ".htm", ".html", ".md", ".odt", ".pdf", ".rtf", ".txt"],
  providers: [
    {
      id: "ollama",
      label: "Ollama (LLM local)",
      description:
        "LLM exécuté sur votre machine via Ollama, sans clé ni frais d'API. Nécessite qu'Ollama tourne et que le modèle soit téléchargé.",
      kind: "llm",
      is_local: true,
      requires_key: false,
      is_demo: false,
      available: false,
      detail: "http://127.0.0.1:11434/v1 · modèle qwen2.5:7b-instruct",
      model: "qwen2.5:7b-instruct",
    },
    {
      id: "libretranslate",
      label: "LibreTranslate (auto-hébergé)",
      description:
        "Serveur de traduction automatique auto-hébergeable, sans frais par caractère. Nécessite une instance LibreTranslate joignable.",
      kind: "mt",
      is_local: true,
      requires_key: false,
      is_demo: false,
      available: false,
      detail: "http://127.0.0.1:5000",
      model: null,
    },
    {
      id: "openai",
      label: "OpenAI (clé BYOK)",
      description:
        "API OpenAI avec votre propre clé, stockée uniquement dans la configuration serveur (jamais envoyée au navigateur).",
      kind: "llm",
      is_local: false,
      requires_key: true,
      is_demo: false,
      available: false,
      detail: "Configurez OPENAI_API_KEY côté serveur.",
      model: "gpt-4o-mini",
    },
    {
      id: "openai_compat",
      label: "LLM compatible OpenAI",
      description:
        "Endpoint compatible OpenAI Chat Completions (LM Studio, vLLM, Groq, Mistral, OpenRouter…), configuré côté serveur.",
      kind: "llm",
      is_local: false,
      requires_key: true,
      is_demo: false,
      available: false,
      detail: "Configurez OPENAI_COMPAT_BASE_URL et OPENAI_COMPAT_MODEL côté serveur.",
      model: null,
    },
    {
      id: "deepl",
      label: "DeepL (clé BYOK)",
      description:
        "API DeepL avec votre propre clé, stockée uniquement dans la configuration serveur (jamais envoyée au navigateur).",
      kind: "mt",
      is_local: false,
      requires_key: true,
      is_demo: false,
      available: false,
      detail: "Configurez DEEPL_API_KEY côté serveur.",
      model: null,
    },
    {
      id: "demo",
      label: "Mode démonstration (hors-ligne)",
      description:
        "Lexique anglais-français intégré, sans réseau ni clé. Utile pour essayer l'interface : il ne produit pas une traduction professionnelle.",
      kind: "demo",
      is_local: true,
      requires_key: false,
      is_demo: true,
      available: true,
      detail: "Aucune configuration requise.",
      model: null,
    },
  ],
  default_provider: "auto",
  auto_order: ["ollama", "libretranslate", "openai", "openai_compat", "deepl", "demo"],
  target_lang: "fr",
  chunk_max_chars: 2800,
  retention_hours: 0,
  ocr_enabled: true,
  limits: { words: null, pages: null, files: null, bytes: null },
  privacy:
    "Les clés API restent exclusivement côté serveur. Le navigateur n'envoie que le document et les options de traduction ; aucune clé n'est exposée.",
};

interface ConfigContextValue {
  config: AppConfig;
  /** null tant que la première requête n'a pas abouti ; false si l'API est injoignable. */
  online: boolean | null;
  refresh: () => void;
}

const ConfigContext = createContext<ConfigContextValue>({
  config: FALLBACK_CONFIG,
  online: null,
  refresh: () => undefined,
});

export function ConfigProvider({ children }: { children: ReactNode }) {
  const [config, setConfig] = useState<AppConfig>(FALLBACK_CONFIG);
  const [online, setOnline] = useState<boolean | null>(null);
  const [tick, setTick] = useState(0);

  const refresh = useCallback(() => setTick((value) => value + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    let alive = true;
    fetchConfig(controller.signal)
      .then((next) => {
        if (!alive) return;
        setConfig(next);
        setOnline(true);
      })
      .catch((error) => {
        if (!alive || controller.signal.aborted) return;
        if ((error as { name?: string }).name === "AbortError") return;
        setOnline(false);
      });
    return () => {
      alive = false;
      controller.abort();
    };
  }, [tick]);

  // Quand l'API est hors ligne, on réessaie discrètement toutes les 20 s.
  useEffect(() => {
    if (online !== false) return;
    const timer = window.setInterval(() => setTick((value) => value + 1), 20000);
    return () => window.clearInterval(timer);
  }, [online]);

  const value = useMemo<ConfigContextValue>(
    () => ({ config, online, refresh }),
    [config, online, refresh],
  );

  return <ConfigContext.Provider value={value}>{children}</ConfigContext.Provider>;
}

export function useConfig(): ConfigContextValue {
  return useContext(ConfigContext);
}
