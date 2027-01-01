"""Cadastro de perfis de chat compatíveis, sem credenciais no TOML."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast
from urllib.parse import urlsplit

import httpx
from textual import on, work
from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static

from tradutor.infra.secrets import PromptSecretStore
from tradutor.providers import OpenAICompatProvider

if TYPE_CHECKING:
    from tradutor.tui.app import TradutorApp


def valid_base(url: str) -> bool:
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if not host or parts.port == 0:
            return False
    except ValueError:
        return False
    local = host in {"localhost", "127.0.0.1", "::1"}
    return (
        (parts.scheme == "https" or (local and parts.scheme == "http"))
        and parts.username is None
        and not any(c in url for c in "?#\\")
        and not any(c.isspace() for c in url)
        and not parts.path.endswith("/chat/completions")
    )


class ProfileScreen(ModalScreen[str | None]):
    BINDINGS = [("escape", "cancel", "Cancelar")]
    CSS = """
    ProfileScreen { align: center middle; }
    #profile-form { width: 62; max-width: 96%; height: auto; max-height: 95%;
        background: $surface; padding: 1 2; border: round $primary; }
    """

    def __init__(self, provider: str = "") -> None:
        super().__init__()
        self.provider = provider
        self._revision = 0

    def compose(self) -> ComposeResult:
        app = cast("TradutorApp", self.app)
        config = app.env.config
        assert config is not None
        saved = config.providers.get(self.provider)
        self.previous_url = app.profile_url(self.provider) if saved else ""
        with VerticalScroll(id="profile-form"):
            yield Label("Servidor compatível com OpenAI • Chat Completions")
            yield Label("Identificador (letras minúsculas, números e hífen)")
            yield Input(
                self.provider.removeprefix("perfil-"), id="profile-id", disabled=bool(saved)
            )
            yield Label("URL base com a versão, sem /chat/completions")
            yield Input(self.previous_url, id="profile-url", placeholder="http://localhost:1234/v1")
            yield Label("Modelo")
            yield Input(saved.model if saved else "", id="profile-model")
            yield Label("Chave da API (em branco mantém a chave do mesmo endereço)")
            yield Input(password=True, id="profile-key")
            yield Static("", id="profile-result", markup=False)
            yield Button("Testar conexão", id="profile-test")
            yield Button("Salvar perfil", id="profile-save", variant="primary")
            yield Button("Cancelar", id="profile-cancel")

    def action_cancel(self) -> None:
        self.dismiss(None)

    @on(Input.Changed)
    def _invalidate_test(self) -> None:
        self._revision += 1
        self.query_one("#profile-result", Static).update("")

    @on(Input.Changed, "#profile-url")
    def _clear_key(self) -> None:
        self.query_one("#profile-key", Input).value = ""

    @on(Button.Pressed)
    def handle_profile(self, event: Button.Pressed) -> None:
        if event.button.id == "profile-cancel":
            self.action_cancel()
            return
        app = cast("TradutorApp", self.app)
        cfg = app.env.config
        assert cfg is not None
        result = self.query_one("#profile-result", Static)
        slug = self.query_one("#profile-id", Input).value.strip()
        name = f"perfil-{slug}"
        url = self.query_one("#profile-url", Input).value.strip().rstrip("/")
        model = self.query_one("#profile-model", Input).value.strip()
        key = self.query_one("#profile-key", Input).value.strip()
        if not re.fullmatch("[a-z0-9][a-z0-9-]*", slug):
            result.update("Use um identificador simples, como trabalho.")
        elif not self.provider and name in cfg.providers:
            result.update("Já existe um perfil com esse nome.")
        elif not valid_base(url):
            result.update("Use HTTPS ou HTTP local, sem credenciais, consulta ou fragmento.")
        elif not model:
            result.update("Informe o modelo.")
        else:
            if not key and self.provider and url == self.previous_url:
                key = app.chain().get(app.key_name_for(name)) or ""
            if not key:
                result.update("Informe uma chave para este endereço.")
            elif event.button.id == "profile-test":
                result.update("Consultando /models…")
                self._check(url, model, key, self._revision)
            else:
                try:
                    app.save_profile(name, url, model, key)
                except Exception:
                    result.update(
                        "Não foi possível salvar. Verifique o cofre e o arquivo de configuração."
                    )
                    return
                self.dismiss(name)

    @work(exclusive=True, exit_on_error=False)
    async def _check(self, url: str, model: str, key: str, revision: int) -> None:
        from asyncio import to_thread

        def check() -> str:
            with httpx.Client(timeout=10) as http:
                client = OpenAICompatProvider(
                    PromptSecretStore(lambda _: key), base_url=url, model=model, http_client=http
                )
                result = client.test_connection()
            if result.models:
                return "Modelos encontrados: " + ", ".join(result.models[:8])
            if result.ok:
                return "Sem lista de modelos. Confirme a chave e o modelo manualmente."
            return result.message

        try:
            message = await to_thread(check)
        except Exception:
            message = "Falha ao testar a conexão."
        if self.is_mounted and self._revision == revision:
            self.query_one("#profile-result", Static).update(message)
