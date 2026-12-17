"""`python -m tools.stubs dev`: the .env merging that makes per-persona hosts work."""

from tools.stubs import dev


def test_merge_env_adds_block_and_comments_out_old_keys():
    text = "DEBUG=True\nCSRF_TRUSTED_ORIGINS=http://localhost:3000\n"
    merged = dev.merge_env(text, {"CSRF_TRUSTED_ORIGINS": "a,b", "VITE_API_URL": ""})

    values = dev._parse_keys("\n".join(line for line in merged.splitlines() if not line.startswith("#")))
    assert values == {"DEBUG": "True", "CSRF_TRUSTED_ORIGINS": "a,b", "VITE_API_URL": ""}
    assert "# (moved to the tools.stubs dev block) CSRF_TRUSTED_ORIGINS=http://localhost:3000" in merged


def test_merge_env_is_idempotent():
    settings = {"A": "1", "B": "2"}
    once = dev.merge_env("X=0\n", settings)
    assert dev.merge_env(once, settings) == once
    assert once.count(dev.BEGIN) == 1


def test_csrf_origins_keep_existing_and_add_persona_hosts():
    origins = dev._csrf_origins({"CSRF_TRUSTED_ORIGINS": "http://example.localhost:9000,http://localhost:3000"})
    parts = origins.split(",")
    assert parts[0] == "http://example.localhost:9000"
    assert "http://*.localhost:3000" in parts
    assert parts.count("http://localhost:3000") == 1


def test_configure_writes_both_env_files(tmp_path, monkeypatch, stub_home):
    backend_env = tmp_path / ".env"
    backend_env.write_text(
        "DJANGO_SETTINGS_MODULE=config.settings.local\nCSRF_TRUSTED_ORIGINS=http://localhost:3000\n"
    )
    monkeypatch.setattr(dev, "BACKEND_ENV", backend_env)
    frontend = tmp_path / "beauty"
    frontend.mkdir()
    (frontend / ".env.local").write_text("VITE_API_URL=http://localhost:8000\nVITE_OTHER=keep\n")

    dev.configure_backend(approval_required=True)
    dev.configure_frontend(frontend)

    backend = dev._parse_keys(
        "\n".join(line for line in backend_env.read_text().splitlines() if not line.startswith("#"))
    )
    assert backend["ENTRA_STUB_ISSUER_ENABLED"] == "True"
    assert "http://*.localhost:3000" in backend["CSRF_TRUSTED_ORIGINS"].split(",")
    assert backend["PROCUREMENT_APPROVAL_REQUIRED"] == "True"
    front_text = (frontend / ".env.local").read_text()
    front = dev._parse_keys("\n".join(line for line in front_text.splitlines() if not line.startswith("#")))
    assert front["VITE_API_URL"] == ""
    assert front["VITE_OTHER"] == "keep"
    assert front["VITE_STUB_ENTRA_URL"] == "http://127.0.0.1:8765"


def test_print_urls_lists_a_host_per_persona(capsys):
    dev.print_urls()
    out = capsys.readouterr().out
    assert "http://olivia.localhost:3000" in out
    assert "http://paul.localhost:3000" in out
