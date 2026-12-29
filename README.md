# Traducteur Fidèle FR

**Chaque mot traduit. Chaque page intacte.**

Application web complète et gratuite de traduction vers le français : vous téléversez un document (`EPUB`, `PDF`, `DOCX`, `ODT`, `RTF`, `HTML`, `Markdown`, `TXT`), vous récupérez une traduction française **intégrale**, dans son **format et sa mise en page d'origine**, avec des **images strictement intactes** et **aucun plafond applicatif** de mots, de pages, de fichiers ou de taille.

Le dépôt contient :

| Partie | Technologie | Rôle |
| --- | --- | --- |
| `backend/` | Python 3.11+ · FastAPI · Uvicorn · SQLite | API HTTP, file d'attente asynchrone, moteurs par format, fournisseurs de traduction, vérification d'intégrité |
| `frontend/` | Next.js 16 (App Router) · React 19 · TypeScript · Tailwind CSS 4 | Interface éditoriale papier/encre : dépôt par glisser-déposer, aperçu source, options, progression temps réel, téléchargement |
| `scripts/` | PowerShell | Lancement en une commande sous Windows |

---

## Sommaire

1. [Ce que fait l'application](#1-ce-que-fait-lapplication)
2. [Garanties de fidélité](#2-garanties-de-fidélité)
3. [Démarrage rapide](#3-démarrage-rapide)
4. [Configuration](#4-configuration)
5. [Fournisseurs de traduction](#5-fournisseurs-de-traduction)
6. [Formats pris en charge](#6-formats-pris-en-charge)
7. [Options de traduction](#7-options-de-traduction)
8. [API HTTP](#8-api-http)
9. [Pipeline interne](#9-pipeline-interne)
10. [Gestion de la mémoire (RAM), du stockage et des reprises](#10-gestion-de-la-mémoire-ram-du-stockage-et-des-reprises)
11. [Tests et vérifications](#11-tests-et-vérifications)
12. [Limites connues, dites franchement](#12-limites-connues-dites-franchement)
13. [Dépannage](#13-dépannage)
14. [Structure du dépôt](#14-structure-du-dépôt)
15. [Sécurité et vie privée](#15-sécurité-et-vie-privée)
16. [Étendre l'application](#16-étendre-lapplication)

---

## 1. Ce que fait l'application

- **Dépôt d'un document** par glisser-déposer ou sélection de fichier (validation immédiate de l'extension et du fichier vide ; un échantillon TXT d'essai est proposé).
- **Aperçu de la source** : les premiers blocs extraits (paragraphe, en-tête, page, chapitre, entrée de sommaire…), le nombre total de blocs et de caractères.
- **Options** : moteur de traduction (avec disponibilité en direct), langue source (détection automatique ou langue explicite), protection des noms propres, protection des codes (URL, e-mails, chemins, références), glossaire de termes imposés.
- **Progression en temps réel** (Server-Sent Events + sondage de secours) : étape (analyse, traduction, reconstruction), pourcentage, lots traduits, page et chapitre en cours, tentatives, temps restant estimé.
- **Survit à la fermeture de l'onglet** : la tâche continue côté serveur et l'interface la retrouve au rechargement. Un serveur redémarré reprend automatiquement les tâches inactives.
- **Annulation, reprise et suppression** : l'annulation est coopérative (interrompt aussi l'appel au fournisseur en cours) ; la reprise réutilise tous les lots déjà traduits ; aucune tâche active ne peut être supprimée par erreur.
- **Téléchargement** du document français dans son format d'origine (ex. `roman.epub` → `roman.fr.epub`) avec **rapport d'intégrité** : blocs traduits, images identiques à l'octet (SHA-256), ressources vérifiées, notes propres au format.
- **Mode démonstration hors-ligne** : si aucun moteur réel n'est configuré, l'application le dit clairement (badge, avertissement sur la tâche, section Transparence) et utilise un lexique anglais → français qui **n'est pas un traducteur professionnel**.

---

## 2. Garanties de fidélité

La fidélité n'est pas qu'une promesse affichée : c'est une suite de contrôles **bloquants**. Au moindre écart, la tâche échoue explicitement plutôt que de livrer un fichier amputé.

| Contrôle | Ce qui est vérifié | Conséquence en cas d'échec |
| --- | --- | --- |
| **Texte intégral** | Chaque segment extrait possède une traduction non vide ; le réassemblage vérifie qu'aucun fragment ni segment ne manque ; chaque bloc est réinjecté dans son emplacement d'origine. | La tâche échoue (`integrity_error`), aucun fichier n'est publié. |
| **Jetons protégés** | Noms propres, codes, URL, e-mails et termes du glossaire sont remplacés par des jetons `{{TFFKEEP_<prefixe>_<n>}}` avant l'envoi, puis contrôlés (ni perdus, ni dupliqués, ni modifiés) et restaurés au retour. | Le lot est rejeté et rejoué ; après épuisement des tentatives, il est scindé en sous-lots. |
| **Images scellées** | Les images ne sont jamais régénérées : empreinte SHA-256 (et dimensions / placement selon le format) comparée avant et après reconstruction. | `integrity_error` : rien n'est publié. |
| **Ressources non textuelles** | CSS, polices, scripts, `mimetype` (EPUB non compressé en premier), entrées ZIP non textuelles, dimensions de pages PDF, etc. | `integrity_error` : rien n'est publié. |
| **Couverture** | Le rapport final indique `segments_translated == segments_total` et un résumé par format (pages, chapitres, ressources). | Publication refusée. |
| **Publication conditionnelle** | `GET /api/jobs/{id}/download` exige le statut `completed` ; l'en-tête `X-Integrity-Verified: true` accompagne le fichier. | HTTP 409 / 410 explicite. |

**Ce qui est garanti par l'application** : la structure, la mise en page, les styles, les images et l'exhaustivité du texte.
**Ce qui dépend du fournisseur choisi** : la qualité linguistique de la traduction (un LLM local ou une API cloud traduit mieux que le lexique de démonstration).

---

## 3. Démarrage rapide

### Prérequis

| Outil | Version | Remarque |
| --- | --- | --- |
| Python | 3.11 ou plus (validé sur 3.14.6) | pour le backend |
| Node.js + npm | Node ≥ 20.9 (validé sur 26.13.0 / npm 11.20.0) | pour le frontend |
| Tesseract OCR | optionnel | uniquement pour les PDF composés de pages scannées (non installé dans l'environnement de développement : voir [Limites connues](#12-limites-connues-dites-franchement)) |

Aucun moteur de traduction payant n'est requis : sans configuration, l'application fonctionne en **mode démonstration hors-ligne**. Pour un usage réel, installez Ollama ou LibreTranslate (gratuits, locaux) ou renseignez une clé API côté serveur.

### Option A — scripts Windows (recommandé)

À la racine du dépôt :

```powershell
# 1. Environnement Python et dépendances (une seule fois)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# 2. Dépendances de l'interface (une seule fois, ou laisser le script le faire)
cd frontend
npm install --no-audit --no-fund
cd ..

# 3. Tout lancer : API + interface dans deux fenêtres, puis ouvre le navigateur
.\dev.cmd
```

Autres entrées :

| Commande | Effet |
| --- | --- |
| `.\dev.cmd` | API (mode développement) + interface `next dev` dans deux fenêtres, ouvre `http://127.0.0.1:3000` dès que l'interface répond. |
| `.\dev.cmd -Prod` | API + build de production puis `next start`. |
| `.\dev.cmd -NoBrowser` | Idem sans ouvrir le navigateur. |
| `.\start-backend.cmd` | API seule sur `http://127.0.0.1:8000` (options : `-Port 8080`, `-Reload`). |
| `.\start-frontend.cmd` | Interface seule en mode dev (options : `-Mode prod -Install`, `-Port 3000`). |

Les scripts utilisent `.venv\Scripts\python.exe` et le `npm` du `PATH`. Ils sont aussi appelables directement : `.\scripts\dev.ps1 -Prod -NoBrowser`.

### Option B — lancement manuel

**Terminal 1 — API :**

```powershell
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# Développement avec rechargement automatique : ajouter --reload
```

**Terminal 2 — interface :**

```powershell
cd frontend
npm run dev
# ou : npm run build ; npm run start
```

### URLs

| Service | URL |
| --- | --- |
| Interface | `http://127.0.0.1:3000` (ou `http://localhost:3000`) |
| API — santé | `http://127.0.0.1:8000/api/health` |
| API — configuration publique | `http://127.0.0.1:8000/api/config` |
| Documentation interactive (Swagger) | `http://127.0.0.1:8000/api/docs` |

> Les origines CORS par défaut sont `http://localhost:3000` et `http://127.0.0.1:3000`. Si vous servez l'interface sur un autre hôte ou port, renseignez `CORS_ORIGINS` (voir ci-dessous).

---

## 4. Configuration

### Backend — `backend/.env`

Copiez `backend/.env.example` en `backend/.env` : le fichier est chargé automatiquement au démarrage (sans jamais écraser les variables déjà présentes dans l'environnement du processus). Toutes les valeurs sont optionnelles.

| Variable | Défaut | Rôle |
| --- | --- | --- |
| `DATA_DIR` | `backend/data` | Stockage persistant (base SQLite, tâches, cache des lots, sorties). |
| `CORS_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Origines navigateur autorisées (séparées par des virgules). |
| `WORKER_CONCURRENCY` | `1` | Nombre de tâches traitées simultanément. |
| `CHUNK_MAX_CHARS` | `2800` | Taille maximale d'un lot envoyé au fournisseur (en caractères). |
| `PROVIDER_TIMEOUT_SECONDS` | `120` | Délai maximal d'un appel au fournisseur (minimum 5). |
| `PROVIDER_MAX_RETRIES` | `3` | Tentatives par lot avant découpage récursif en sous-lots. |
| `RETRY_BACKOFF_SECONDS` / `MAX_RETRY_BACKOFF_SECONDS` | `1.5` / `20` | Backoff exponentiel entre deux tentatives. |
| `UPLOAD_READ_CHUNK_BYTES` | `1048576` | Taille de lecture des téléversements en flux (1 Mio). |
| `DEFAULT_PROVIDER` | `auto` | Fournisseur proposé par défaut (`auto`, `ollama`, `libretranslate`, `openai`, `openai_compat`, `deepl`, `demo`). |
| `AUTO_PROVIDER_ORDER` | `ollama,libretranslate,openai,openai_compat,deepl,demo` | Ordre essayé quand « Automatique » est demandé. |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | `http://127.0.0.1:11434/v1` / `qwen2.5:7b-instruct` | LLM local Ollama. |
| `LIBRETRANSLATE_URL` / `LIBRETRANSLATE_API_KEY` | `http://127.0.0.1:5000` / vide | Instance LibreTranslate (auto-hébergée ou compatible). |
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL` | vide / `https://api.openai.com/v1` / `gpt-4o-mini` | OpenAI (BYOK). La clé active le fournisseur. |
| `OPENAI_COMPAT_BASE_URL` / `OPENAI_COMPAT_API_KEY` / `OPENAI_COMPAT_MODEL` / `OPENAI_COMPAT_LABEL` | vide | Tout endpoint compatible OpenAI (Groq, Mistral, OpenRouter, LM Studio, vLLM…). Activé si URL **et** modèle sont renseignés. |
| `DEEPL_API_KEY` / `DEEPL_BASE_URL` | vide / `https://api-free.deepl.com` | DeepL (BYOK). `https://api.deepl.com` pour l'offre payante. |
| `LLM_JSON_MODE` / `LLM_MAX_TOKENS` / `LLM_TEMPERATURE` | `true` / `4096` / `0.0` | Réglages des fournisseurs LLM. `LLM_JSON_MODE=false` si le serveur refuse `response_format`. |
| `OCR_ENABLED` / `OCR_LANGUAGES` / `OCR_DPI` / `OCR_TIMEOUT_SECONDS` | `true` / `eng+fra` / `300` / `180` | OCR Tesseract des pages PDF scannées. |
| `SCANNED_PAGE_MIN_CHARS` / `SCANNED_BACKGROUND_FALLBACK` | `12` / `#ffffff` | Seuil de détection d'une page scannée ; fond utilisé pour masquer l'image si nécessaire. |
| `JOB_RETENTION_HOURS` | `168` (7 jours) | Purge au démarrage des tâches terminées plus anciennes ; `0` = conservation illimitée. Les tâches actives ne sont jamais purgées. |

> **Aucune de ces variables n'impose de plafond de mots, de pages, de fichiers ou de taille.** Ce sont des paramètres techniques de traitement, de reprise et de rétention.

### Frontend — `frontend/.env.local`

Copiez `frontend/.env.example` en `frontend/.env.local` si l'API n'est pas sur `http://127.0.0.1:8000` :

```dotenv
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
```

Cette variable est lue **au moment du build** (`npm run build`) : reconstruisez après modification. Aucune clé API n'est jamais placée côté frontend.

---

## 5. Fournisseurs de traduction

Tous les fournisseurs implémentent la même interface `TranslationProvider` (`backend/app/providers/base.py`) : le pipeline documentaire ne dépend d'aucun fournisseur concret. `ProviderRegistry.register(provider)` permet d'en ajouter un (tests, intégration interne).

| `id` | Type | Clé requise | Local possible | Comment l'activer |
| --- | --- | --- | --- | --- |
| `ollama` | LLM local (API compatible OpenAI) | non | oui | Ollama démarré **et modèle tiré** : `ollama pull qwen2.5:7b-instruct`. Le contrôle de disponibilité vérifie explicitement la présence du modèle. |
| `libretranslate` | Traduction automatique neuronale | non (optionnelle) | oui | Instance joignable sur `LIBRETRANSLATE_URL` (ex. `docker run -p 5000:5000 libretranslate/libretranslate`, ou une instance existante). |
| `openai` | LLM cloud | oui (BYOK) | non | `OPENAI_API_KEY` (+ éventuellement `OPENAI_MODEL`). |
| `openai_compat` | Tout endpoint Chat Completions | selon l'endpoint | oui si URL locale | `OPENAI_COMPAT_BASE_URL` + `OPENAI_COMPAT_MODEL` (+ clé si nécessaire). |
| `deepl` | Traduction automatique DeepL | oui (BYOK) | non | `DEEPL_API_KEY` (+ `DEEPL_BASE_URL` pour l'offre payante). |
| `demo` | Lexique hors-ligne | non | oui | Toujours disponible. **Non professionnel** : sert à essayer l'interface et le pipeline. |

**Sélection automatique (`auto`)** : les fournisseurs sont testés dans l'ordre de `AUTO_PROVIDER_ORDER` (par défaut `ollama`, `libretranslate`, `openai`, `openai_compat`, `deepl`, `demo`). Le premier disponible est utilisé ; si aucun ne l'est, la tâche bascule sur `demo`. Un fournisseur explicitement choisi mais indisponible produit une erreur explicite (`provider_unavailable`).

**Mode démonstration** : chaque tâche exécutée avec `demo` porte l'avertissement correspondant dans `warnings`, `provider_is_demo: true` et le libellé `Démo hors-ligne (lexique)`. L'interface l'affiche en badge et dans l'encart « À savoir ».

**Clés API** : stockées uniquement dans l'environnement du serveur, jamais renvoyées par `/api/config` (vérifié par test), jamais envoyées au navigateur, jamais journalisées.

---

## 6. Formats pris en charge

| Format | Extensions | Moteur | Ce qui est préservé |
| --- | --- | --- | --- |
| **EPUB** | `.epub` | ZIP + XHTML + OPF + NCX | Chapitres XHTML, OPF (titre, créateur, langue, description, sujets, sommaire), NCX, CSS, polices, images, `mimetype` non compressé en première entrée ; seules les chaînes textuelles changent. |
| **PDF** | `.pdf` | PyMuPDF (MuPDF) + OCR Tesseract | Extraction par page avec coordonnées, police, taille, couleur, alignement ; réinjection française dans les zones d'origine par rédaction ciblée puis `insert_textbox` avec ajustement ; images et tracés intacts ; dimensions de pages inchangées ; OCR si page scannée. |
| **DOCX** | `.docx` | OOXML (lxml / python-docx) | Paragraphes, runs (gras, italique, couleurs), tableaux, en-têtes, pieds de page, notes, propriétés, styles, images et toutes les autres parties du paquet. |
| **ODT** | `.odt` | OpenDocument (ZIP/XML) | `content.xml`, `styles.xml` (en-têtes/pieds), `meta.xml`, images, styles, champs, tableaux. |
| **RTF** | `.rtf` | Analyseur dédié | Mots de contrôle, groupes de style, tables de couleurs/polices, données `\pict` strictement inchangées ; les sauts de ligne du balisage aux bords des segments sont conservés. |
| **HTML** | `.html`, `.htm` | BeautifulSoup / lxml | Balises, attributs, scripts, styles et chemins d'images ; seul le texte des nœuds texte est traduit. |
| **Markdown** | `.md`, `.markdown` | Analyseur dédié | Titres, listes, tableaux, blocs de code, URLs et images ; la syntaxe reste intacte. |
| **Texte brut** | `.txt` | Détection d'encodage | Lignes, espaces et encodage d'origine (UTF-8, UTF-16, cp1252…) ; sortie nommée `<nom>.fr.txt`. |

Toute autre extension est refusée dès le téléversement (**HTTP 415**), sans créer de tâche. Le fichier de sortie reprend le format et l'extension de la source (ex. `livre.epub` → `livre.fr.epub`, `rapport.pdf` → `rapport.fr.pdf`).

---

## 7. Options de traduction

Champ `options` de `POST /api/jobs` (JSON sérialisé dans le formulaire multipart) :

| Option | Défaut | Description |
| --- | --- | --- |
| `source_lang` | `"auto"` | `auto` ou code de langue (`en`, `es`, `de`, `it`, `pt`, `nl`, `ru`, `pl`, `sv`, `da`, `no`, `fi`, `cs`, `ro`, `el`, `tr`, `uk`, `ar`, `he`, `zh`, `ja`, `ko`…). |
| `target_lang` | `"fr"` | Fixé au français (`Literal["fr"]`). |
| `preserve_names` | `true` | Protège noms propres, lieux, marques, organisations par jetons. |
| `preserve_codes` | `true` | Protège URL, e-mails, chemins, références et codes techniques par jetons. |
| `glossary` | `[]` | Liste `{ "source": "...", "target": "..." }` ; les termes source sont remplacés par des jetons puis restaurés avec la traduction imposée, partout dans le document. |
| `provider` | `"auto"` | `auto` ou identifiant de fournisseur configuré. |

Les jetons utilisent le format `{{TFFKEEP_<prefixe>_<n>}}`. Un jeton perdu, dupliqué ou altéré par le fournisseur invalide le lot, qui est rejoué puis découpé si nécessaire.

---

## 8. API HTTP

Base : `http://127.0.0.1:8000`. Documentation interactive : `/api/docs`.

| Méthode | Chemin | Description |
| --- | --- | --- |
| `GET` | `/` | Résumé JSON de l'API. |
| `GET` | `/api/health` | `{status, app, version, time}`. |
| `GET` | `/api/config` | Formats, extensions, fournisseurs **sans aucune clé** (disponibilité, description, détail), ordre auto, langue cible, taille de lot, rétention, OCR, `limits` (toutes `null`), politique de confidentialité. |
| `POST` | `/api/jobs` | Multipart : `file` + `options` (JSON). Répond **202** avec le `JobState` initial. Erreurs : 400 (nom/extension/fichier vide), 415 (format non supporté), 422 (options ou fournisseur invalides). |
| `GET` | `/api/jobs` | 30 dernières tâches (`limit` 1–100), résumés. |
| `GET` | `/api/jobs/{id}` | `JobState` complet (options, progression, statistiques, aperçu source, avertissements, rapport d'intégrité). |
| `GET` | `/api/jobs/{id}/preview` | `SourcePreview` (409 tant que l'extraction n'est pas terminée). |
| `GET` | `/api/jobs/{id}/events` | Flux **SSE** : événement `state` à chaque changement, puis `done` (`{id, status}`) aux statuts terminaux ; `: ping` toutes les 15 s ; événement `error` si la tâche est supprimée. |
| `GET` | `/api/jobs/{id}/download` | Fichier traduit (`Content-Disposition: attachment`, nom encodé RFC 5987), en-têtes `X-Integrity-Verified` et `Cache-Control: no-store`. 409 si non terminé, 410 si purgé. |
| `POST` | `/api/jobs/{id}/cancel` | Annulation coopérative. 409 si déjà terminée. |
| `POST` | `/api/jobs/{id}/resume` | Remet en file une tâche `failed` ou `cancelled` (202) ; 409 pour tout autre statut. Les lots déjà traduits sont réutilisés. |
| `DELETE` | `/api/jobs/{id}` | Supprime la tâche, ses fichiers et son cache (204). 409 si la tâche est encore active. |

**Exemple — créer une tâche :**

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/jobs `
  -F "file=@roman.epub" `
  -F 'options={"source_lang":"en","target_lang":"fr","preserve_names":true,"preserve_codes":true,"glossary":[{"source":"First Chapter","target":"Chapitre Premier"}],"provider":"auto"}'
```

**Statuts d'une tâche** : `queued` → `extracting` → `translating` → `rebuilding` → `completed` | `failed` | `cancelled`.

**Codes d'erreur métier** (`error_code`) : `unsupported_format`, `extraction_error`, `ocr_required`, `ocr_unavailable`, `provider_unknown`, `provider_unavailable`, `auth`, `timeout`, `temporary`, `integrity_error`, `rebuild_error`, `cancelled`, `internal_error`…

**Flux SSE :**

```
event: state
data: {"id":"…","status":"translating","progress":{"percent":42.5,"chunks_completed":3,"chunks_total":8,"current_chapter":"Chapitre IV",…}}

event: done
data: {"id":"…","status":"completed"}
```

---

## 9. Pipeline interne

```
Téléversement en flux ─► source/input<ext>
        │
        ▼
[1] Extraction (moteur du format) ─► work/segments.jsonl   (1 ligne JSON par bloc de texte, avec localisateur)
        │                            └─ work/<format>_meta.json, work/pdf/pages/…, work/pdf_meta.json (PDF)
        ▼
[2] Découpage sans perte ─► work/chunks.jsonl + work/chunks_index.json (offsets)
        │
        ▼
[3] Traduction par lots ─► protection par jetons ─► fournisseur ─► contrôle des jetons ─► cache
        │                   work/translated/chunk-XXXXXX.json (écriture atomique)
        │                   (retries + backoff ; échec persistant ─► sous-lots récursifs)
        ▼
[4] Réassemblage + vérification de couverture (aucun fragment / segment manquant)
        │
        ▼
[5] Reconstruction dans le format d'origine ─► output/<nom>.fr.<ext>
        │
        ▼
[6] Rapport d'intégrité (images SHA-256, ressources, dimensions, notes) ─► publié ou tâche en échec
```

- **Découpage récursif** : les phrases sont découpées au mieux (fin de phrase, ponctuation, espaces) sans jamais perdre un caractère ; la concaténation des fragments et des séparateurs redonne exactement le texte d'origine. Un lot ne mélange jamais deux pages ni deux chapitres.
- **Cache par lot** : chaque lot réussi est écrit atomiquement (`*.tmp` puis remplacement). Une reprise (annulation, erreur, redémarrage du serveur) relit les lots déjà valides et ne retraduit que le reste.
- **Répartition des traductions** : dans les formats à runs/spans multiples (DOCX, ODT, EPUB, HTML, RTF), une traduction unique est répartie proportionnellement entre les emplacements d'origine en coupant de préférence aux débuts de mots ; la concaténation reste exactement la traduction.

---

## 10. Gestion de la mémoire (RAM), du stockage et des reprises

### Principes

1. **Téléversement en flux** : l'API lit le fichier par blocs (`UPLOAD_READ_CHUNK_BYTES`, 1 Mio par défaut) et l'écrit directement dans `data/jobs/<id>/source/`. Aucun plafond de taille n'est imposé par l'application ; la limite éventuelle est celle de votre disque ou de votre hébergeur.
2. **Segments et lots sur disque** : le texte extrait est écrit au fil de l'eau dans `segments.jsonl`, puis découpé en lots indexés par offsets dans `chunks.jsonl`. La traduction ne charge qu'un lot à la fois (`CHUNK_MAX_CHARS`, 2 800 caractères par défaut) ; le cache est consulté lot par lot.
3. **Pas de livre entier en mémoire** : dans les formats à archive (EPUB, DOCX, ODT), chaque membre XML est traité puis libéré ; en PDF, les pages sont parcourues et leurs métadonnées écrites sur disque ; la reconstruction relit les traductions lot par lot. La mémoire vive dépend du **plus gros chapitre/bloc unitaire** et du **lot en cours**, pas de la taille totale du document.
4. **SQLite en mode WAL** : `data/jobs.sqlite3` ne contient que l'état des tâches (JSON), pas le texte des documents.
5. **Concurrence maîtrisée** : `WORKER_CONCURRENCY=1` par défaut. Chaque worker traite une tâche à la fois ; augmentez cette valeur uniquement si le fournisseur et la machine suivent (un LLM local sature vite).
6. **Reprise après redémarrage** : au démarrage, les tâches non terminales sont remises en file ; les lots déjà traduits sont relus depuis leur cache (quasi instantané pour la partie effectuée).
7. **Rétention** : `JOB_RETENTION_HOURS` (168 h par défaut) purge au démarrage les tâches terminées plus anciennes que le délai ; `0` désactive la purge. `DELETE /api/jobs/{id}` supprime immédiatement la tâche et tout son dossier.

### Ordres de grandeur observés (mode démonstration, cette machine)

| Élément | Mesure indicative |
| --- | --- |
| API FastAPI au repos (modules PyMuPDF/OCR chargés) | ≈ 90–105 Mo de mémoire privée |
| Serveur Next.js (`next start`) au repos | ≈ 90 Mo de mémoire privée |
| Tâche TXT de 300 caractères | < 1 Mo sur disque |
| EPUB de 2,7 Ko (16 blocs, 4 lots) | quelques dizaines de Ko de cache |
| PDF de 16,7 Ko (2 pages, 4 blocs, 2 lots) | quelques centaines de Ko (images d'origine conservées + cache) |

### Dimensionner pour de gros documents

| Situation | Recommandation |
| --- | --- |
| **Livre entier / centaines de pages** | Laissez `WORKER_CONCURRENCY=1` si vous utilisez un LLM local. La mémoire reste bornée par les lots ; prévoyez de l'espace disque ≈ 2 à 3 fois la taille de la source (extraction + cache + sortie). |
| **LLM local (Ollama)** | La mémoire est surtout consommée par le modèle (plusieurs Go selon sa taille), pas par l'application. Réduisez `CHUNK_MAX_CHARS` (ex. 1 800) et/ou `LLM_MAX_TOKENS` si le contexte du modèle est petit ou si les réponses JSON sont tronquées. |
| **API cloud (OpenAI, DeepL…)** | Augmentez `CHUNK_MAX_CHARS` (ex. 4 000–6 000) pour réduire le nombre d'appels ; ajustez `WORKER_CONCURRENCY` selon les limites de débit de votre compte. |
| **PDF très lourds en images** | Les images ne sont pas régénérées mais la réécriture PDF conserve les flux d'images ; prévoyez de l'espace disque et un timeout fournisseur suffisant. |
| **Réponses lentes** | `PROVIDER_TIMEOUT_SECONDS` (120 s par défaut), `PROVIDER_MAX_RETRIES`, backoff. Une tâche lente n'est jamais interrompue par l'application. |
| **Disque plein** | La tâche échoue avec un message explicite ; libérez de l'espace ou supprimez d'anciennes tâches (`DELETE` ou `JOB_RETENTION_HOURS`). |

### Ce que « sans plafond » veut dire — et ne veut pas dire

- **Aucune limite applicative** : `GET /api/config` renvoie `limits: {words: null, pages: null, files: null, bytes: null}`. Aucun code ne refuse un fichier sur un nombre de mots, de pages, de fichiers ou une taille.
- **Les limites réelles restent celles de votre environnement** :
  - hébergeur / disque / RAM pour le stockage et le traitement ;
  - fournisseur de traduction : quotas, débit, longueur de contexte, coût par caractère (OpenAI, DeepL) ;
  - pour les très gros documents, la durée de traitement est proportionnelle au nombre de lots et à la latence du fournisseur.
- Ces limites-là sont **affichées telles quelles** dans le message d'erreur ou la section Transparence ; elles ne sont jamais masquées.

---

## 11. Tests et vérifications

### Backend — 101 tests, tous verts

```powershell
cd backend
..\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt   # une seule fois
..\.venv\Scripts\python.exe -m pytest -q                              # ~27 s
```

| Fichier | Tests | Couverture |
| --- | --- | --- |
| `tests/test_chunking.py` | 19 | Découpage sans perte, invariants de concaténation, limites de lots, frontières de pages/chapitres, JSONL + offsets, index monotone. |
| `tests/test_textguard.py` | 11 | Jetons de noms propres/codes/glossaire, détection de perte/duplication, restauration. |
| `tests/test_providers.py` | 14 | Démo, prompts, JSON du LLM, clés manquantes/superflues, fallback sans `response_format`, erreurs HTTP, santé Ollama (modèle non tiré → indisponible), registre, aucune clé exposée. |
| `tests/test_formats_text.py` | 10 | TXT, Markdown, HTML : extraction, réinjection, encodages, blocs de code, scripts/styles intacts. |
| `tests/test_formats_office.py` | 7 | DOCX, ODT, EPUB : styles, runs, tableaux, en-têtes, images SHA-256, `mimetype`, OPF/NCX. |
| `tests/test_formats_pdf.py` | 8 | Extraction/réinjection PDF, artefacts `pdf_meta.json` / `pages/NNNNN.json`, expansion sans troncature, tracés intacts, OCR indisponible / requis / simulé. |
| `tests/test_runner.py` | 20 | Pipeline complet, démo, options + glossaire, fournisseur inconnu, retries/backoff/timeout, erreurs non rejouables, épuisement, sous-lots récursifs, perte de jeton, réponse partielle, reprise via cache, redémarrage, annulation + reprise, annulation en file, suppression/purge, chapitres Markdown, document vide. |
| `tests/test_api.py` | 12 | `/api/config` sans clés, 415/400/422, nom assaini, cycle complet TXT (upload, aperçu, téléchargement, suppression), EPUB de bout en bout, SSE `state`→`done`, annulation + reprise + conflits 409, aperçu 409, échec + reprise. |

### Frontend

```powershell
cd frontend
npm run typecheck   # tsc --noEmit
npm run build       # build de production Next.js
```

### Vérifications effectuées dans cet environnement

- `pytest -q` : **101 passed**.
- `tsc --noEmit` : aucune erreur ; `npm run build` : compilation et génération statique réussies (Next.js 16.5.3, Turbopack).
- **Parcours navigateur réel** (interface de production + API réelles, mode démo) :
  - échantillon TXT : dépôt, traduction, rapport d'intégrité (2/2 blocs), téléchargement `extrait-essai.fr.txt` (317 octets, structure conservée), suppression avec confirmation ;
  - EPUB avec image : glisser-déposer, glossaire `First Chapter` → `Chapitre Premier`, 16/16 blocs, image 1/1 identique (SHA-256), 3/3 ressources vérifiées, 4 lots, téléchargement ; contrôle du ZIP de sortie : `mimetype` en première entrée non compressée, CSS/image inchangées, seuls `content.opf`, `chapter1.xhtml`, `chapter2.xhtml`, `toc.ncx` modifiés, glossaire appliqué dans le chapitre et le NCX ;
  - PDF 2 pages avec image : 4/4 blocs, 1/1 image identique, 1/1 ressource, dimensions de pages inchangées ; étapes observées en direct : analyse → traduction → reconstruction → terminé ;
  - DOCX avec image, tableau, en-tête et pied de page : 7/7 blocs, 17/17 ressources non textuelles, 1/1 image identique, 3 lots ; suppression et vérification de la disparition côté API et disque.
- **Cas Ollama sans modèle** : détecté et corrigé pendant la recette (le contrôle de disponibilité déclarait Ollama prêt avec une liste de modèles vide) ; un test dédié couvre ce cas, et l'interface affiche désormais « Ollama (LLM local) — indisponible » avec le message `ollama pull …`, tandis que le mode automatique bascule sur le mode démo.

---

## 12. Limites connues, dites franchement

- **Qualité linguistique** : la fidélité de structure est garantie par l'application ; le rendu dépend du fournisseur. Le mode démonstration utilise un petit lexique anglais → français : il ne produit **pas** une traduction professionnelle et le dit sur chaque tâche.
- **PDF** : le texte français est réinséré dans les zones d'origine avec ajustement de police et de hauteur ; les mises en page très denses (colonnes multiples, tableaux complexes, texte incrusté dans une image) peuvent déplacer un bloc ou nécessiter plus d'espace. Les images ne sont jamais régénérées.
- **PDF scannés (OCR)** : nécessitent le binaire **Tesseract** et les paquets de langue (`eng`, `fra`) installés sur le serveur. Ils ne sont pas présents dans l'environnement de développement : le chemin OCR est couvert par des tests avec OCR simulé, et l'absence de Tesseract produit une erreur explicite (`ocr_unavailable` / `ocr_required`) sans livrer de fichier vide. Windows : installez Tesseract (ex. `winget install UB-Mannheim.TesseractOCR`) et assurez-vous qu'il est dans le `PATH`, ou renseignez `pytesseract.tesseract_cmd`.
- **Polices PDF** : la réinjection utilise les polices intégrées de MuPDF et les polices Liberation livrées dans `backend/app/assets/fonts` ; une police exotique d'origine peut ne pas être reproduite à l'identique dans le PDF français.
- **Éléments conservés tels quels** : les commentaires, scripts, métadonnées non textuelles, champs calculés, notes de bas de page très particulières ou contenus intégrés dans des objets non textuels ne sont pas traduits (par conception : ils ne sont pas du texte courant).
- **Formats anciens** : `.doc`, `.xls`, `.ppt`, `.pages` ne sont pas pris en charge (convertissez-les au préalable).
- **Mode démonstration** : le lexique est volontairement limité ; il ne traduit que des mots anglais courants et laisse le reste tel quel.
- **Authentification** : l'API n'inclut pas de comptes utilisateurs (usage local ou réseau de confiance). Pour une exposition publique, placez-la derrière un reverse proxy avec authentification et limite de débit.
- **SSE derrière un reverse proxy** : les en-têtes `X-Accel-Buffering: no` et `Cache-Control: no-cache` sont envoyés ; si votre proxy bufferise malgré tout, l'interface bascule automatiquement sur un sondage toutes les 1,5 s.

---

## 13. Dépannage

| Symptôme | Cause probable | Solution |
| --- | --- | --- |
| Badge « API hors ligne » dans l'en-tête | API non démarrée ou mauvaise URL | Démarrez `start-backend.cmd` ; vérifiez `NEXT_PUBLIC_API_URL` dans `frontend/.env.local` puis reconstruisez. |
| Erreur CORS dans la console du navigateur | Origine non autorisée | Ajoutez l'origine exacte à `CORS_ORIGINS` (ex. `http://localhost:3000,http://127.0.0.1:3000`) et redémarrez l'API. |
| « Ollama (LLM local) — indisponible » | Ollama arrêté ou modèle non tiré | Démarrez Ollama, puis `ollama pull qwen2.5:7b-instruct` (ou changez `OLLAMA_MODEL`). |
| « Modèle … absent de la liste du fournisseur » (OpenAI compatible) | Le nom de modèle ne correspond pas à ceux exposés | Vérifiez `OPENAI_COMPAT_MODEL` / `OPENAI_MODEL`. |
| HTTP 415 au téléversement | Extension non prise en charge | Utilisez `.epub`, `.pdf`, `.docx`, `.odt`, `.rtf`, `.html`, `.htm`, `.md`, `.markdown`, `.txt`. |
| HTTP 422 « Options invalides » ou « Fournisseur demandé inconnu » | JSON d'options mal formé, glossaire incomplet ou fournisseur non configuré | Corrigez les options ; choisissez « Automatique » ou un fournisseur listé. |
| HTTP 409 sur `resume` | La tâche n'est ni `failed` ni `cancelled` | Attendez la fin, ou annulez d'abord. |
| HTTP 409 sur `DELETE` | Tâche encore active | Annulez-la puis attendez le statut `cancelled`/`failed`. |
| HTTP 410 au téléchargement | Sortie purgée (rétention) | Relancez la traduction. |
| `ocr_unavailable` / `ocr_required` | PDF scanné sans Tesseract | Installez Tesseract + langues, ou utilisez un PDF avec couche texte. |
| Tâche bloquée en « Traduction en cours » longtemps | Fournisseur lent ou muet | C'est le timeout fournisseur (`PROVIDER_TIMEOUT_SECONDS`) et les retries qui s'appliquent ; consultez les journaux de l'API ; annulez et reprenez, les lots déjà faits sont conservés. |
| Le port 3000 ou 8000 est occupé | Autre processus | `.\scripts\start-backend.ps1 -Port 8080`, `.\scripts\start-frontend.ps1 -Port 3001` (et adaptez `NEXT_PUBLIC_API_URL` / `CORS_ORIGINS`). |
| Erreur `python` introuvable pour créer `.venv` | Python absent du `PATH` | Installez Python 3.11+ depuis python.org en cochant « Add python.exe to PATH ». |

Journaux : la console du script backend (Uvicorn) et la console du script frontend (Next.js). Les erreurs métier sont aussi visibles dans l'interface (message, code, conseil de résolution).

---

## 14. Structure du dépôt

```
traducteur-fidele-fr/
├─ README.md                     Ce document
├─ .gitignore
├─ dev.cmd / start-backend.cmd / start-frontend.cmd   Raccourcis Windows
├─ scripts/
│  ├─ dev.ps1                    Lance API + interface et ouvre le navigateur
│  ├─ start-backend.ps1          Uvicorn avec .venv
│  └─ start-frontend.ps1         next dev ou build + next start
├─ backend/
│  ├─ requirements.txt           Dépendances d'exécution
│  ├─ requirements-dev.txt       + pytest
│  ├─ .env.example               Toutes les variables de configuration
│  ├─ pytest.ini
│  ├─ app/
│  │  ├─ main.py                 create_app(), CORS, gestionnaires d'erreurs, lifespan
│  │  ├─ config.py               Settings (env + backend/.env)
│  │  ├─ models.py               JobState, JobOptions, Progress, IntegrityReport, SourcePreview…
│  │  ├─ api/routes.py           Toutes les routes /api/*
│  │  ├─ assets/fonts/           Polices Liberation (réinjection PDF)
│  │  ├─ core/
│  │  │  ├─ chunking.py          Découpage sans perte, lots JSONL + offsets
│  │  │  ├─ textguard.py         Jetons de protection (noms, codes, glossaire)
│  │  │  ├─ encoding.py          Détection d'encodage (TXT/HTML/RTF)
│  │  │  ├─ html_dom.py          Extraction/réinjection des nœuds texte HTML/XHTML
│  │  │  ├─ ocr.py               Tesseract (pytesseract) pour PDF scannés
│  │  │  ├─ storage.py           Arborescence data/jobs/<id>/{source,work,output}
│  │  │  └─ store.py             JobStore SQLite (WAL)
│  │  ├─ providers/
│  │  │  ├─ base.py              TranslationProvider, erreurs, types
│  │  │  ├─ registry.py          Registre, santé, sélection auto
│  │  │  ├─ demo.py              Lexique hors-ligne
│  │  │  ├─ openai_compat.py     Ollama / OpenAI / compatible (Chat Completions)
│  │  │  ├─ libretranslate.py    LibreTranslate
│  │  │  └─ deepl.py             DeepL
│  │  ├─ formats/
│  │  │  ├─ base.py              FormatEngine, ExtractContext, RebuildContext, SegmentSink
│  │  │  ├─ registry.py          Registre des moteurs + extensions
│  │  │  └─ epub.py · pdf.py · docx.py · odt.py · rtf.py · html.py · markdown.py · txt.py
│  │  └─ services/
│  │     ├─ queue.py             JobManager : workers, annulation, reprise, suppression, purge
│  │     └─ translator.py        TranslationRunner : extraction → lots → traduction → reconstruction
│  ├─ tests/                     101 tests (pytest) + fabriques de documents
│  └─ data/                      Créé à l'exécution (ignoré par git) : jobs.sqlite3, jobs/<id>/…
└─ frontend/
   ├─ package.json · package-lock.json · next.config.ts · tsconfig.json · postcss.config.mjs
   ├─ .env.example               NEXT_PUBLIC_API_URL
   └─ src/
      ├─ app/
      │  ├─ layout.tsx            Métadonnées fr, polices locales Fraunces + Manrope
      │  ├─ globals.css           Thème Tailwind v4 (papier, encre, vermillon), composants
      │  ├─ icon.svg              Favicon
      │  └─ page.tsx              Assemblage des sections
      ├─ lib/
      │  ├─ types.ts              Miroir TypeScript des modèles backend
      │  ├─ api.ts                Client API (XHR + progression d'upload, SSE, download, actions)
      │  └─ labels.ts             Statuts, langues, tailles, durées, conseils d'erreur
      └─ components/
         ├─ ConfigProvider.tsx     Configuration /api/config + repli statique + indicateur en ligne
         ├─ SiteHeader.tsx · Hero.tsx · ProofSheet.tsx
         ├─ TranslatorWorkspace.tsx  Cycle complet : fichier, options, envoi, suivi, actions
         ├─ UploadDropzone.tsx · OptionsPanel.tsx · PreviewPanel.tsx · JobPanel.tsx
         ├─ ProtocolSection.tsx · FormatsSection.tsx · TransparencySection.tsx · SiteFooter.tsx
         └─ icons.tsx
```

### Arborescence d'une tâche sur disque

```
backend/data/
├─ jobs.sqlite3                       État des tâches (SQLite WAL)
└─ jobs/<id>/
   ├─ source/input<ext>               Copie exacte du fichier téléversé
   ├─ work/
   │  ├─ segments.jsonl               Blocs de texte extraits (id, texte, localisateur, page, chapitre…)
   │  ├─ chunks.jsonl                 Fragments des lots
   │  ├─ chunks_index.json            Index des lots (offsets, métadonnées)
   │  ├─ <format>_meta.json           Métadonnées du format (PDF : work/pdf_meta.json + work/pdf/pages/…)
   │  └─ translated/chunk-XXXXXX.json Cache atomique par lot traduit
   └─ output/<nom>.fr.<ext>           Document français final
```

---

## 15. Sécurité et vie privée

- **Clés API** : uniquement côté serveur (`backend/.env` ou variables d'environnement). `/api/config` n'expose que des descriptions et un état de disponibilité — un test vérifie qu'aucune clé n'apparaît dans la charge utile.
- **Navigateur** : n'envoie que le document et les options ; aucune télémétrie, aucun CDN tiers, polices servies localement par le paquet npm `@fontsource-variable`.
- **Fichiers** : stockés uniquement dans `DATA_DIR` sur votre serveur. Les noms de tâches sont des UUID ; les noms de fichiers sont assainis (pas de traversée de chemin).
- **Destinations des données** : avec un moteur local (Ollama, LibreTranslate auto-hébergé, démo), le texte ne quitte pas votre machine. Avec OpenAI, DeepL ou un endpoint compatible, seuls les **fragments de texte** (et le glossaire) sont envoyés au fournisseur que **vous** avez configuré ; les images ne sont jamais envoyées.
- **Suppression** : `DELETE /api/jobs/{id}` efface la tâche, sa base, sa source, son cache et sa sortie. La rétention (`JOB_RETENTION_HOURS`) automatise le nettoyage.
- **Sans authentification intégrée** : pour une exposition publique, protégez l'accès par un reverse proxy (authentification, HTTPS, limitation de débit). N'exposez jamais `backend/.env`.

---

## 16. Étendre l'application

- **Ajouter un fournisseur** : héritez de `TranslationProvider` (`providers/base.py`), implémentez `translate(units, options)` (retour `{id: texte}` strictement complet) et `health()`, puis enregistrez-le via `ProviderRegistry.register(...)` ou ajoutez-le à `_build()`.
- **Ajouter un format** : héritez de `FormatEngine` (`formats/base.py`), implémentez `extract(ctx)` (écrit chaque bloc via `ctx.add(id, texte, locator=…, page=…, chapter=…)`) et `rebuild(ctx)` (réinjecte via `ctx.tr(id)` et retourne un `RebuildResult` avec `IntegrityReport`), puis ajoutez le moteur à `_ENGINES` dans `formats/registry.py`.
- **Changer l'apparence** : les jetons de thème (couleurs, polices, ombres) sont centralisés dans `frontend/src/app/globals.css` (`@theme`).

---

*Traducteur Fidèle FR — application gratuite, sans plafond applicatif, transparente sur ses fournisseurs et ses limites.*
#   t r a d u c t e u r  
 