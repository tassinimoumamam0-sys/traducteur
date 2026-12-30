from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.storage import job_paths
from app.main import create_app
from app.models import JobOptions, JobState, JobStatus
from app.providers.registry import ProviderRegistry
from tests.factories import make_epub, make_png_bytes
from tests.helpers import FakeProvider, make_registry, wait_terminal_sync


class ThreadBlockingProvider(FakeProvider):
    """Fournisseur qui bloque l'appel jusqu'à autorisation depuis le thread de test."""

    def __init__(self, provider_id: str = "fake") -> None:
        super().__init__(provider_id=provider_id)
        self.started = threading.Event()
        self.release = threading.Event()
        self.handler = self._handle

    async def _handle(self, provider, units, options):
        self.started.set()
        await asyncio.to_thread(self.release.wait, 10.0)
        return {unit.id: f"FR:{unit.text}" for unit in units}


def _client(settings: Settings, providers: ProviderRegistry | None = None) -> TestClient:
    app = create_app(settings, providers=providers)
    return TestClient(app)


def _upload(client: TestClient, filename: str, data: bytes, options: dict | None = None, content_type: str = "application/octet-stream"):
    form: dict[str, str] = {}
    if options is not None:
        form["options"] = json.dumps(options)
    return client.post("/api/jobs", files={"file": (filename, data, content_type)}, data=form)


# ---------------------------------------------------------------------------
# Santé, configuration, confidentialité des clés
# ---------------------------------------------------------------------------


def test_health_and_config_never_expose_api_keys(settings):
    secret_settings = Settings(
        data_dir=settings.data_dir,
        auto_order=["demo"],
        openai_api_key="sk-test-ultra-secret-key",
        openai_base_url="http://127.0.0.1:9/v1",
        deepl_api_key="deepl-ultra-secret-key",
        openai_compat_base_url="http://127.0.0.1:9/v1",
        openai_compat_api_key="compat-ultra-secret-key",
        openai_compat_model="modele-test",
    )
    registry = ProviderRegistry(secret_settings)
    with _client(secret_settings, providers=registry) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        response = client.get("/api/config")
        assert response.status_code == 200
        raw = response.text
        for secret in ("sk-test-ultra-secret-key", "deepl-ultra-secret-key", "compat-ultra-secret-key"):
            assert secret not in raw
        config = response.json()
        assert config["target_lang"] == "fr"
        assert config["limits"] == {"words": None, "pages": None, "files": None, "bytes": None}
        assert "côté serveur" in config["privacy"]
        ids = [p["id"] for p in config["providers"]]
        assert ids == ["ollama", "libretranslate", "openai", "openai_compat", "deepl", "demo"]
        for provider in config["providers"]:
            assert set(provider) == {
                "id", "label", "description", "kind", "is_local", "requires_key",
                "is_demo", "available", "detail", "model",
            }
        extensions = set(config["supported_extensions"])
        assert {".epub", ".pdf", ".docx", ".odt", ".txt", ".html", ".md", ".rtf"} <= extensions
        formats = {f["format_id"] for f in config["formats"]}
        assert {"epub", "pdf", "docx", "odt", "txt", "html", "md", "rtf"} <= formats
        assert any(p["id"] == "demo" and p["is_demo"] for p in config["providers"])


def test_root_endpoint_points_to_docs(settings):
    with _client(settings) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert response.json()["docs"] == "/api/docs"


# ---------------------------------------------------------------------------
# Validation des téléversements
# ---------------------------------------------------------------------------


def test_upload_unsupported_extension_returns_415(settings):
    with _client(settings) as client:
        response = _upload(client, "archive.zip", b"PK\x03\x04data")
        assert response.status_code == 415
        body = response.json()
        assert "code" in body and "detail" in body
        assert ".txt" in body["detail"] or ".epub" in body["detail"]
        jobs_dir = settings.data_dir / "jobs"
        assert not any(jobs_dir.iterdir())


def test_upload_without_extension_or_empty_or_nameless_is_rejected(settings):
    with _client(settings) as client:
        no_ext = _upload(client, "sans_extension", b"hello")
        assert no_ext.status_code == 400
        assert "extension" in no_ext.json()["detail"]

        empty = _upload(client, "vide.txt", b"")
        assert empty.status_code == 400
        assert "vide" in empty.json()["detail"]

        # Nom réduit à des caractères interdits → pas de nom exploitable.
        weird = _upload(client, "***", b"hello")
        assert weird.status_code == 400
        assert "nom" in weird.json()["detail"]

        # Aucun fichier fourni → 422 avec message lisible.
        missing = client.post("/api/jobs", data={})
        assert missing.status_code == 422
        assert "Requête invalide" in missing.json()["detail"]
        jobs_dir = settings.data_dir / "jobs"
        assert not any(jobs_dir.iterdir())


def test_invalid_options_and_unknown_provider_return_422(settings):
    with _client(settings) as client:
        bad_json = client.post(
            "/api/jobs",
            files={"file": ("a.txt", b"Hello.", "text/plain")},
            data={"options": "{not json"},
        )
        assert bad_json.status_code == 422
        assert "Options invalides" in bad_json.json()["detail"]

        bad_target = _upload(client, "a.txt", b"Hello.", {"target_lang": "de"})
        assert bad_target.status_code == 422

        bad_bool = _upload(client, "a.txt", b"Hello.", {"preserve_names": "peut-être"})
        assert bad_bool.status_code == 422

        bad_lang = _upload(client, "a.txt", b"Hello.", {"source_lang": "français!"})
        assert bad_lang.status_code == 422

        unknown = _upload(client, "a.txt", b"Hello.", {"provider": "fournisseur_bidon"})
        assert unknown.status_code == 422
        assert "fournisseur_bidon" in unknown.json()["detail"]
        assert "demo" in unknown.json()["detail"]


def test_upload_filename_is_sanitized_and_output_keeps_stem(settings):
    with _client(settings) as client:
        response = _upload(client, "..\\..\\dossier\\Roman Final.TXT", b"Hello world.\n")
        assert response.status_code == 202
        job = response.json()
        assert job["filename"] == "Roman Final.TXT"
        assert job["format"] == "txt"
        final = wait_terminal_sync(client, job["id"])
        assert final["status"] == "completed", final.get("error")
        assert final["output_filename"] == "Roman Final.fr.TXT"

        download = client.get(f"/api/jobs/{job['id']}/download")
        assert download.status_code == 200
        disposition = download.headers["content-disposition"]
        assert "attachment" in disposition
        assert "roman%20final.fr.txt" in disposition.lower()
        assert download.headers["x-integrity-verified"] == "true"
        assert "Bonjour" in download.text and "monde" in download.text


# ---------------------------------------------------------------------------
# Cycle de vie complet avec le fournisseur de démonstration
# ---------------------------------------------------------------------------


def test_full_lifecycle_demo_provider_download_preview_list_delete(settings):
    with _client(settings) as client:
        response = _upload(
            client,
            "note.txt",
            b"Hello world. This is a faithful book.\nSecond line.\n",
            {"provider": "auto", "preserve_names": True},
            "text/plain",
        )
        assert response.status_code == 202
        created = response.json()
        job_id = created["id"]
        assert created["status"] in {"queued", "extracting", "translating", "rebuilding", "completed"}

        final = wait_terminal_sync(client, job_id)
        assert final["status"] == "completed", final.get("error")
        assert final["provider_requested"] == "auto"
        assert final["provider_used"] == "demo"
        assert final["provider_is_demo"] is True
        assert any("démonstration" in w for w in final["warnings"])
        assert final["integrity"]["verified"] is True
        assert final["output_filename"] == "note.fr.txt"
        assert final["stats"]["segments_translated"] == final["stats"]["segments_total"] == 2
        assert final["progress"]["percent"] == 100.0

        # Aperçu source.
        preview = client.get(f"/api/jobs/{job_id}/preview")
        assert preview.status_code == 200
        preview_json = preview.json()
        assert preview_json["total_blocks"] == 2
        assert preview_json["blocks"][0]["text"].startswith("Hello world.")
        assert all(len(b["text"]) <= 400 for b in preview_json["blocks"])

        # Liste des tâches.
        listing = client.get("/api/jobs")
        assert listing.status_code == 200
        items = listing.json()
        assert items[0]["id"] == job_id and items[0]["status"] == "completed"
        assert items[0]["percent"] == 100.0
        assert client.get("/api/jobs?limit=0").status_code == 422

        # Téléchargement du fichier français.
        download = client.get(f"/api/jobs/{job_id}/download")
        assert download.status_code == 200
        assert download.headers["content-type"].startswith("text/plain")
        assert "attachment" in download.headers["content-disposition"]
        assert "note.fr.txt" in download.headers["content-disposition"]
        assert download.headers["x-integrity-verified"] == "true"
        assert download.headers["cache-control"] == "no-store"
        assert "Bonjour" in download.text and "monde" in download.text
        assert "livre fidèle" in download.text or "fidèle" in download.text
        assert download.text.count("\n") == 2

        # Annuler ou reprendre une tâche terminée → 409.
        assert client.post(f"/api/jobs/{job_id}/cancel").status_code == 409
        assert client.post(f"/api/jobs/{job_id}/resume").status_code == 409

        # Suppression puis 404 partout.
        deleted = client.delete(f"/api/jobs/{job_id}")
        assert deleted.status_code == 204
        assert client.get(f"/api/jobs/{job_id}").status_code == 404
        assert client.get(f"/api/jobs/{job_id}/download").status_code == 404
        assert client.get(f"/api/jobs/{job_id}/preview").status_code == 404
        assert client.get(f"/api/jobs/{job_id}/events").status_code == 404
        assert client.post(f"/api/jobs/{job_id}/resume").status_code == 404
        assert client.post(f"/api/jobs/{job_id}/cancel").status_code == 404
        assert client.delete(f"/api/jobs/{job_id}").status_code == 404
        assert not job_paths(settings, job_id).root.exists()


def test_upload_epub_and_download_same_format_with_image_intact(settings):
    image_bytes = make_png_bytes((90, 40, 120), (50, 70))
    source_file = make_epub(settings.data_dir.parent / "source.epub", image_bytes=image_bytes)
    data = source_file.read_bytes()
    with _client(settings) as client:
        response = _upload(client, "livre.epub", data, {"provider": "auto"})
        assert response.status_code == 202
        job_id = response.json()["id"]
        final = wait_terminal_sync(client, job_id)
        assert final["status"] == "completed", final.get("error")
        assert final["format"] == "epub"
        assert final["output_filename"] == "livre.fr.epub"
        assert final["integrity"]["images_unchanged"] == final["integrity"]["images_total"] == 1

        download = client.get(f"/api/jobs/{job_id}/download")
        assert download.status_code == 200
        assert download.headers["content-type"] == "application/epub+zip"
        assert download.content[:2] == b"PK"
        out_path = settings.data_dir.parent / "download.epub"
        out_path.write_bytes(download.content)
        import zipfile

        with zipfile.ZipFile(out_path) as zf:
            assert zf.infolist()[0].filename == "mimetype"
            assert zf.infolist()[0].compress_type == zipfile.ZIP_STORED
            assert zf.testzip() is None
            assert zf.read("OEBPS/images/cover.png") == image_bytes
            assert b"Bonjour" in zf.read("OEBPS/text/chapter1.xhtml")


# ---------------------------------------------------------------------------
# SSE
# ---------------------------------------------------------------------------


def test_sse_stream_emits_state_updates_then_done(settings):
    provider = FakeProvider("fake")
    registry = make_registry(settings, provider)
    with _client(settings, providers=registry) as client:
        response = _upload(client, "flux.txt", b"Hello world.\n", {"provider": "fake"})
        assert response.status_code == 202
        job_id = response.json()["id"]

        events: list[tuple[str, dict]] = []
        with client.stream("GET", f"/api/jobs/{job_id}/events") as stream:
            assert stream.status_code == 200
            assert stream.headers["content-type"].startswith("text/event-stream")
            assert stream.headers["cache-control"] == "no-cache, no-transform"
            event_name: str | None = None
            for line in stream.iter_lines():
                if line.startswith("event: "):
                    event_name = line[len("event: "):]
                elif line.startswith("data: "):
                    events.append((event_name or "", json.loads(line[len("data: "):])))

        names = [name for name, _ in events]
        assert names[0] == "state"
        assert names[-1] == "done"
        assert all(name == "state" for name in names[:-1])
        assert events[-1][1] == {"id": job_id, "status": "completed"}
        statuses = [payload["status"] for name, payload in events if name == "state"]
        assert statuses[-1] == "completed"
        # La progression a bien été émise par étapes (au moins un état non final).
        assert any(status != "completed" for status in statuses)


# ---------------------------------------------------------------------------
# Annulation, reprise, conflits, aperçu indisponible
# ---------------------------------------------------------------------------


def test_cancel_active_job_then_resume_and_conflicts(settings):
    provider = ThreadBlockingProvider("fake")
    registry = make_registry(settings, provider)
    with _client(settings, providers=registry) as client:
        response = _upload(client, "bloque.txt", b"Hello world.\n", {"provider": "fake"})
        assert response.status_code == 202
        job_id = response.json()["id"]
        assert provider.started.wait(timeout=8.0), "Le fournisseur n'a jamais été appelé."

        running = client.get(f"/api/jobs/{job_id}").json()
        assert running["status"] == "translating"

        # Téléchargement et suppression impossibles tant que la tâche est active.
        assert client.get(f"/api/jobs/{job_id}/download").status_code == 409
        conflict = client.delete(f"/api/jobs/{job_id}")
        assert conflict.status_code == 409
        assert "active" in conflict.json()["detail"]

        cancelled = client.post(f"/api/jobs/{job_id}/cancel")
        assert cancelled.status_code == 200
        body = cancelled.json()
        assert body["status"] == "cancelled"
        assert body["error_code"] == "cancelled"
        assert body["completed_at"] is not None
        # Annuler une tâche déjà annulée est sans effet (idempotent).
        again = client.post(f"/api/jobs/{job_id}/cancel")
        assert again.status_code == 200 and again.json()["status"] == "cancelled"
        assert client.get(f"/api/jobs/{job_id}/download").status_code == 409
        # Annulée, la tâche peut être supprimée…
        assert client.delete(f"/api/jobs/{job_id}").status_code == 204

    # …ou reprise : le fournisseur est de nouveau appelé et la tâche aboutit.
    second = ThreadBlockingProvider("fake")
    registry2 = make_registry(settings, second)
    second.release.set()
    with _client(settings, providers=registry2) as client:
        response = _upload(client, "reprise.txt", b"Hello world.\n", {"provider": "fake"})
        assert response.status_code == 202
        job_id = response.json()["id"]
        final = wait_terminal_sync(client, job_id)
        assert final["status"] == "completed", final.get("error")
        download = client.get(f"/api/jobs/{job_id}/download")
        assert download.status_code == 200
        assert download.text == "FR:Hello world.\n"


def test_preview_returns_409_before_extraction(settings):
    with _client(settings) as client:
        store = client.app.state.store
        now = time.time()
        state = JobState(
            id="enattente",
            filename="attente.txt",
            format="txt",
            media_type="text/plain; charset=utf-8",
            size_bytes=10,
            created_at=now,
            updated_at=now,
            status=JobStatus.queued,
            options=JobOptions(),
        )
        store.create(state)
        assert client.get("/api/jobs/enattente").status_code == 200
        preview = client.get("/api/jobs/enattente/preview")
        assert preview.status_code == 409
        assert "aperçu" in preview.json()["detail"]
        assert client.get("/api/jobs/inconnu").status_code == 404
        assert client.get("/api/jobs/inconnu/preview").status_code == 404


def test_failed_job_exposes_error_and_resume_is_accepted(settings):
    def handler(provider, units, options):
        # Première tentative : erreur non rejouable → échec immédiat.
        if len(provider.calls) == 1:
            from tests.helpers import fatal_error

            raise fatal_error("Clé invalide", code="auth")
        return {unit.id: f"FR:{unit.text}" for unit in units}

    provider = FakeProvider("fake", handler=handler)
    registry = make_registry(settings, provider)
    with _client(settings, providers=registry) as client:
        response = _upload(client, "echec.txt", b"Hello world.\n", {"provider": "fake"})
        job_id = response.json()["id"]
        failed = wait_terminal_sync(client, job_id)
        assert failed["status"] == "failed"
        assert failed["error_code"] == "auth"
        assert "Clé invalide" in failed["error"]
        assert failed["output_filename"] is None
        assert client.get(f"/api/jobs/{job_id}/download").status_code == 409

        resumed = client.post(f"/api/jobs/{job_id}/resume")
        assert resumed.status_code == 202
        assert resumed.json()["status"] == "queued"
        assert resumed.json()["error"] is None
        final = wait_terminal_sync(client, job_id)
        assert final["status"] == "completed", final.get("error")
        assert len(provider.calls) == 2
        assert client.get(f"/api/jobs/{job_id}/download").text == "FR:Hello world.\n"
