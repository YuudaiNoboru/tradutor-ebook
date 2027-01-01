"""Aplicativo Textual (decisao D10): telas e estado da sessao.

``TradutorApp`` recebe um ``AppEnv`` injetavel (config, cadeia de
segredos, fabrica de provider e contador de tokens) — nos testes, o
ambiente e montado com fakes; em producao, defaults reais.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from textual import on, work
from textual.app import App, ComposeResult
from textual.widgets import Header
from textual.worker import Worker, WorkerState

from tradutor.domain import Translator
from tradutor.domain.secrets import SecretStore
from tradutor.epub.container import Ebook
from tradutor.infra.config import AppConfig, write_config
from tradutor.infra.secrets import (
    ChainedSecretStore,
    KeyringSecretStore,
    PromptSecretStore,
    build_secret_chain,
)
from tradutor.providers import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    OpenAICompatProvider,
    ProviderDiscoveryError,
    create_discovered_provider,
)
from tradutor.translate.pipeline import RunResult
from tradutor.translate.planner import (
    BookPlan,
    CacheStatus,
    default_work_dir_for,
)
from tradutor.tui.screens.book import BookScreen
from tradutor.tui.screens.config import ConfigScreen
from tradutor.tui.screens.estimate import EstimateScreen
from tradutor.tui.screens.help import HelpScreen
from tradutor.tui.screens.progress import ProgressScreen
from tradutor.tui.screens.report import ReportScreen
from tradutor.tui.screens.update import UpdateModal
from tradutor.tui.screens.welcome import WelcomeScreen
from tradutor.tui.widgets import VersionFooter

APP_CSS = """
Screen {
    align: center top;
}
ModalScreen {
    align: center middle;
}
.screen-title {
    text-style: bold;
    text-align: center;
    color: $text;
    margin-bottom: 1;
}
.center-row {
    align: center middle;
    margin-top: 1;
    height: auto;
}
.center-row Button {
    margin: 0 1;
}
.app-title {
    text-style: bold;
    text-align: center;
    color: $accent;
    margin-bottom: 1;
}
.welcome-text {
    text-align: center;
    margin-top: 1;
    margin-bottom: 1;
}
.welcome-hint {
    text-align: center;
    margin-top: 1;
    margin-bottom: 1;
    color: $warning;
}
.form-hint {
    color: $text-muted;
}
.error-title {
    text-style: bold;
    color: $error;
    margin-bottom: 1;
}
.error-message {
    margin-bottom: 1;
}
#error-dialog {
    width: 72;
    max-width: 90%;
    height: auto;
    border: round $error;
    background: $panel;
    padding: 1 2;
}
"""


@dataclass
class AppEnv:
    """Dependencias injetaveis da TUI (producao ou testes)."""

    config: AppConfig | None = None
    config_path: Path | None = None
    chain: SecretStore | None = None
    key_backend: SecretStore | None = None
    provider_factory: Callable[[], Translator] | None = None
    token_counter: Callable[[str], int] | None = None
    latency_seconds: float = 20.0
    max_tokens: int = 3000
    work_dir_for: Callable[[Path], Path] = default_work_dir_for

    def __post_init__(self) -> None:
        if self.config_path is None:
            from tradutor.infra.config import default_config_path

            self.config_path = default_config_path()
        if self.config is None:
            from tradutor.infra.config import load_config

            self.config = load_config(self.config_path)


@dataclass
class Session:
    """Estado transitorio da sessao: livro, plano, cache e resultado."""

    ebook: Ebook | None = None
    book_hash: str = ""
    work_dir: Path | None = None
    plan: BookPlan | None = None
    cache: CacheStatus | None = None
    reset: bool = False
    enable_quality_passes: bool = True
    outcome: RunResult | None = None
    notice: str = ""


class TradutorApp(App[None]):
    """TUI do tradutor: boas-vindas -> config -> livro -> estimativa -> progresso -> relatorio."""

    TITLE = "LiberLingua"
    SUB_TITLE = "Tradutor de EPUBs"
    CSS = APP_CSS
    BINDINGS = [
        ("q", "quit", "Sair"),
        ("c", "config", "Configuração"),
        ("h", "help", "Ajuda"),
    ]
    SCREENS = {
        "welcome": WelcomeScreen,
        "config": ConfigScreen,
        "book": BookScreen,
        "estimate": EstimateScreen,
        "progress": ProgressScreen,
        "report": ReportScreen,
        "help": HelpScreen,
    }

    def __init__(self, env: AppEnv | None = None) -> None:
        super().__init__()
        self.env = env if env is not None else AppEnv()
        self.session = Session()
        self._chain: SecretStore | None = None
        self._token_counter: Callable[[str], int] | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        yield VersionFooter()

    def on_mount(self) -> None:
        from tradutor.infra.updater import is_frozen_windows

        if self.env.config and self.env.config.theme:
            self.theme = self.env.config.theme

        self.push_screen("welcome" if not self.has_key() else "book")

        if is_frozen_windows() and self.env.config and self.env.config.update.auto_check:
            self._check_update_worker()

    def watch_theme(self, theme: str) -> None:
        if self.env and self.env.config and self.env.config.theme != theme:
            self.env.config.theme = theme
            with contextlib.suppress(OSError):
                write_config(self.env.config, self.env.config_path)

    @work(thread=True, name="check-update", exit_on_error=False)
    def _check_update_worker(self) -> dict[str, Any] | None:
        from tradutor import __version__
        from tradutor.infra.updater import check_for_update

        return check_for_update(__version__)

    @on(Worker.StateChanged)
    def _on_update_checked(self, event: Worker.StateChanged) -> None:
        if event.worker.name != "check-update":
            return
        if event.state is WorkerState.SUCCESS:
            result = event.worker.result
            if result:
                self.push_screen(UpdateModal(result))

    def action_config(self) -> None:
        self.push_screen("config")

    def action_help(self) -> None:
        self.push_screen("help")

    def reset_session(self) -> None:
        self.session = Session()

    def chain(self) -> SecretStore:
        if self._chain is None:
            self._chain = (
                self.env.chain
                if self.env.chain is not None
                else build_secret_chain(env=os.environ, keyring_store=KeyringSecretStore())
            )
        return self._chain

    def profile_url(self, provider: str) -> str:
        config = self.env.config
        assert config is not None
        ref = config.providers[provider].profile_ref
        return self.chain().get(f"profile:{ref}:url") or ""

    def save_profile(self, name: str, url: str, model: str, key: str) -> None:
        from uuid import uuid4

        from tradutor.infra.config import ProviderConfig

        config = self.env.config
        assert config is not None
        previous = config.providers.get(name)
        if not name.startswith("perfil-") or (previous and not previous.profile_ref):
            raise ValueError("Provedor reservado")
        ref = (
            previous.profile_ref
            if previous
            and url == self.profile_url(name)
            and key == self.chain().get(self.key_name_for(name))
            else uuid4().hex
        )
        backend = self.env.key_backend or KeyringSecretStore()
        setter = getattr(backend, "set", None)
        if not callable(setter):
            raise ValueError("Cofre indisponível")
        setter(f"profile:{ref}:url", url)
        setter(f"profile:{ref}:key", key)
        updated = config.model_copy(deep=True)
        updated.providers[name] = (previous or ProviderConfig()).model_copy(
            update={"profile_ref": ref, "model": model}
        )
        write_config(updated, self.env.config_path)
        config.providers = updated.providers

    def key_name_for(self, provider: str) -> str:
        saved = self.env.config.providers.get(provider) if self.env.config else None
        if saved and saved.profile_ref:
            return f"profile:{saved.profile_ref}:key"
        return f"{provider.upper()}_API_KEY"

    def has_key(self) -> bool:
        if self.env.config is None:
            return False
        if self.env.config.family == "machine_translation":
            return True
        provider = self.env.config.provider
        return bool(self.chain().get(self.key_name_for(provider)))

    def save_key(self, key: str, provider: str | None = None) -> None:
        p = provider or (self.env.config.provider if self.env.config else "deepseek")
        backend = self.env.key_backend if self.env.key_backend is not None else KeyringSecretStore()
        setter = getattr(backend, "set", None)
        if callable(setter):
            setter(self.key_name_for(p), key)

    def token_counter(self) -> Callable[[str], int]:
        if self._token_counter is None:
            from tradutor.translate.batching import tiktoken_counter

            self._token_counter = (
                self.env.token_counter if self.env.token_counter is not None else tiktoken_counter()
            )
        return self._token_counter

    def build_provider(
        self,
        key_override: str | None = None,
        provider_name: str | None = None,
        model_name: str | None = None,
        family: str | None = None,
    ) -> Translator:
        if self.env.provider_factory is not None:
            return self.env.provider_factory()
        config = self.env.config
        assert config is not None, "configuração necessária para inicializar provedor"
        provider_to_use = provider_name or config.provider
        family_to_use = family or config.family
        if family_to_use == "machine_translation":
            limits = config.machine_translation
            return cast(
                Translator,
                create_discovered_provider(
                    provider_to_use,
                    family="machine_translation",
                    delay_seconds=limits.delay_seconds,
                    timeout=limits.timeout_seconds,
                    max_retries=3,
                ),
            )

        chain = self.chain()
        key_name = self.key_name_for(provider_to_use)
        if key_override:
            chain = ChainedSecretStore([PromptSecretStore(lambda _name: key_override), chain])
        provider_config = config.providers.get(provider_to_use)
        if provider_config:
            if provider_config.profile_ref:
                base_url = self.profile_url(provider_to_use)
                if not base_url:
                    raise ValueError("Endereço indisponível no cofre. Edite o perfil.")
                return OpenAICompatProvider(
                    chain,
                    base_url=base_url,
                    model=model_name or provider_config.model,
                    key_name=key_name,
                )
            base_url = provider_config.base_url
            model = model_name or provider_config.model
        else:
            base_url = (
                "https://api.deepseek.com"
                if provider_to_use == "deepseek"
                else "https://openrouter.ai/api/v1"
                if provider_to_use == "openrouter"
                else DEFAULT_BASE_URL
            )
            model = model_name or DEFAULT_MODEL
        try:
            return cast(
                Translator,
                create_discovered_provider(
                    provider_to_use,
                    family="llm",
                    secret_store=chain,
                    base_url=base_url,
                    model=model,
                    key_name=key_name,
                ),
            )
        except ProviderDiscoveryError:
            return OpenAICompatProvider(chain, base_url=base_url, model=model, key_name=key_name)

    def save_settings(
        self,
        *,
        provider: str,
        model: str,
        source: str,
        target: str,
        policy: str,
        parallelism: int,
        family: str | None = None,
    ) -> None:
        config = self.env.config
        assert config is not None, "configuração necessária para salvar preferências"
        if family is not None:
            config.family = family
        config.provider = provider

        if config.family != "machine_translation":
            if provider not in config.providers:
                if provider == "deepseek":
                    base_url = "https://api.deepseek.com"
                elif provider == "openrouter":
                    base_url = "https://openrouter.ai/api/v1"
                else:
                    base_url = DEFAULT_BASE_URL
                from tradutor.infra.config import ProviderConfig

                config.providers[provider] = ProviderConfig(base_url=base_url, model=model)
            else:
                config.providers[provider].model = model

        config.translation.source = source
        config.translation.target = target
        config.translation.policy = policy
        config.execution.parallelism = parallelism
        write_config(config, self.env.config_path)
