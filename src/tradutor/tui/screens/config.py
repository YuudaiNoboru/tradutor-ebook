"""Tela de configuracao (tarefa 9.2).

Provider, chave sempre mascarada (com teste de conexao), idiomas,
politica de termos e paralelismo. Salvar persiste as configuracoes no
arquivo TOML e a chave no cofre do sistema.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Button, Checkbox, Header, Input, Label, Select, Static
from textual.worker import Worker, WorkerState

from tradutor.providers import (
    ConnectionResult,
    discover_providers,
    get_provider_description,
    test_provider_connection,
)
from tradutor.providers.discovery import ProviderDiscoveryError
from tradutor.tui.screens.profile import ProfileScreen
from tradutor.tui.widgets import VersionFooter

if TYPE_CHECKING:
    from tradutor.tui.app import TradutorApp

POLICY_OPTIONS = [
    ("Traduzir termos", "traduzir"),
    ("Manter originais", "manter"),
    ("Hibrido (1a com original entre parenteses)", "hibrido"),
]

FORM_CSS = """
ConfigScreen {
    align: center top;
}
#config-form {
    width: 82;
    max-width: 95%;
    height: auto;
    margin-top: 1;
    margin-bottom: 1;
}
#config-columns {
    height: auto;
}
.config-column {
    width: 38;
    margin: 0 1;
    height: auto;
}
#config-form Label {
    margin-top: 1;
}
#profile-buttons { height: auto; }
#test-result {
    margin-top: 1;
    text-align: center;
}
"""


class ConfigScreen(Screen[None]):
    """Formulario de configuracao da traducao."""

    CSS = FORM_CSS
    BINDINGS = [
        Binding("c", "none", "", show=False),
        Binding("escape", "back", "Voltar"),
    ]

    @property
    def tradutor_app(self) -> TradutorApp:
        return cast("TradutorApp", self.app)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._selected_models: dict[str, str] = {}
        self._provider_models: dict[str, list[str]] = {}
        self._manual_input_active: dict[str, bool] = {}
        self._last_provider: str = ""
        self._connection_worker: Worker[ConnectionResult] | None = None

    def action_back(self) -> None:
        self.app.pop_screen()

    def compose(self) -> ComposeResult:
        config = self.tradutor_app.env.config
        assert config is not None
        provider_options = self._provider_options(config.family)
        provider_values = [value for _, value in provider_options]
        default_provider = (
            config.provider if config.provider in provider_values else provider_values[0]
        )
        yield Header()
        with Vertical(id="config-form"):
            yield Static("Configuracao", classes="screen-title")
            with Horizontal(id="config-columns"):
                with Vertical(classes="config-column"):
                    yield Label("Família")
                    yield Select(
                        [("LLMs", "llm"), ("Tradução automática", "machine_translation")],
                        value=config.family,
                        id="family",
                    )
                    yield Label("Provedor")
                    yield Select(
                        provider_options,
                        prompt="Selecione o provedor",
                        value=default_provider,
                        id="provider",
                    )
                    with Horizontal(id="profile-buttons"):
                        yield Button("Novo perfil", id="add-profile")
                        yield Button("Editar perfil", id="edit-profile")
                    yield Label("Modelo")
                    yield Select(
                        [],
                        prompt="Realize o teste de conexao para listar modelos...",
                        id="model-select",
                    )
                    yield Input(
                        placeholder="digite o nome do modelo (ex: deepseek-v4-flash)",
                        id="model",
                    )
                    yield Label("Chave da API (mascarada)")
                    yield Input(
                        placeholder="digite a chave nova (vazia = manter a atual)",
                        password=True,
                        id="key",
                    )
                    yield Static(self._key_hint(), classes="form-hint", id="key-hint")
                    yield Static(
                        "Experimental: endpoint não oficial, sem chave/modelo; limites e bloqueios remotos.",
                        classes="form-hint",
                        id="machine-warning",
                    )
                    yield Static("", classes="form-hint", id="machine-info")
                with Vertical(classes="config-column"):
                    yield Label("Idioma de origem ('auto' detecta)")
                    yield Input(value=config.translation.source, id="source")
                    yield Label("Idioma de destino")
                    yield Select(
                        [
                            ("Português (pt-BR)", "pt-BR"),
                            ("Inglês (en-US)", "en-US"),
                            ("Espanhol (es-ES)", "es-ES"),
                            ("Francês (fr-FR)", "fr-FR"),
                            ("Italiano (it-IT)", "it-IT"),
                            ("Alemão (de-DE)", "de-DE"),
                            ("Outro (Digitar manual...)", "outro"),
                        ],
                        value=config.translation.target
                        if config.translation.target
                        in ["pt-BR", "en-US", "es-ES", "fr-FR", "it-IT", "de-DE"]
                        else "outro",
                        id="target-select",
                    )
                    yield Input(
                        value=config.translation.target,
                        placeholder="digite o código do idioma (ex: pt-BR)",
                        id="target",
                    )
                    yield Label("Politica de termos tecnicos")
                    yield Select(POLICY_OPTIONS, value=config.translation.policy, id="policy")
                    yield Label("Paralelismo (lotes em simultaneo)")
                    yield Input(
                        value=str(config.execution.parallelism),
                        type="integer",
                        id="parallelism",
                    )
                    yield Static("", classes="form-hint", id="parallelism-hint")
                    yield Label("Atualizações automáticas", id="updates-label")
                    yield Checkbox(
                        "Checar atualizações ao iniciar",
                        value=config.update.auto_check,
                        id="auto-check",
                    )
                    yield Button("Verificar atualizações", id="check-now", variant="primary")
            yield Static("", id="test-result", markup=False)
            with Horizontal(classes="center-row"):
                yield Button("Testar conexao", id="test", variant="primary")
                yield Button("Salvar", id="save")
                yield Button("Voltar", id="back")
        yield VersionFooter()

    def on_mount(self) -> None:
        config = self.tradutor_app.env.config
        assert config is not None
        for name, p_config in config.providers.items():
            if p_config.model:
                self._selected_models[name] = p_config.model
                self._provider_models[name] = [p_config.model]

        target_select = self.query_one("#target-select", Select)
        self.query_one("#target", Input).display = target_select.value == "outro"

        provider_select = self.query_one("#provider", Select)
        if provider_select.value is not None:
            provider_name = str(provider_select.value)
            self._last_provider = provider_name
            self._update_model_widgets(provider_name)
            self._apply_family_visibility()

        self._update_parallelism_hint()

        from tradutor.infra.updater import is_frozen_windows

        if not is_frozen_windows():
            self.query_one("#updates-label").display = False
            self.query_one("#auto-check").display = False
            self.query_one("#check-now").display = False

    def _apply_family_visibility(self, family: str | None = None) -> None:
        selected = family or self._current_family()
        machine = selected == "machine_translation"
        self.query_one("#profile-buttons").display = not machine
        cfg = self.tradutor_app.env.config
        current = str(self.query_one("#provider", Select).value)
        saved = cfg.providers.get(current) if cfg else None
        self.query_one("#edit-profile").disabled = not (saved and saved.profile_ref)
        for widget_id in ("key", "key-hint"):
            self.query_one(f"#{widget_id}").display = not machine
        warning = self.query_one("#machine-warning", Static)
        warning.display = machine
        info = self.query_one("#machine-info", Static)
        info.display = machine
        if machine:
            warning.update(self._machine_warning())
            cfg = self.tradutor_app.env.config
            assert cfg is not None
            mt = cfg.machine_translation
            info.update(
                f"Perfil: {mt.variant} | Limite: {mt.max_batch_chars} caracteres / "
                f"{mt.max_batch_items} blocos | Atraso: {mt.delay_seconds}s | "
                "Paralelismo efetivo: 1 (sem glossário, guia de estilo e tom ou política de termos)"
            )
            self.query_one("#model-select").display = False
            self.query_one("#model").display = False
        self.query_one("#policy").display = not machine
        self._update_parallelism_hint(family=selected)

    def _provider_options(self, family: str) -> list[tuple[str, str]]:
        """Opções (rótulo, ID) descobertas por módulo, sem registro central."""
        try:
            discovered = discover_providers(family)
        except ProviderDiscoveryError:
            discovered = ()
        options = [(item.display_name, item.provider_id) for item in discovered]
        if family == "llm":
            known = {item.provider_id for item in discovered}
            cfg = self.tradutor_app.env.config
            assert cfg is not None
            options.extend((name, name) for name in sorted(cfg.providers) if name not in known)
        return options

    def _on_family_changed(self, family: str) -> None:
        self._clear_connection()
        provider_select = self.query_one("#provider", Select)
        options = self._provider_options(family)
        values = [value for _, value in options]
        current = str(provider_select.value)
        with provider_select.prevent(Select.Changed):
            provider_select.set_options(options)
            provider_select.value = current if current in values else values[0]
        self._last_provider = str(provider_select.value)
        self._update_model_widgets(self._last_provider)
        self._update_key_hint(self._last_provider)
        self._apply_family_visibility(family)
        self._update_parallelism_hint(self._last_provider, family)
        self._clamp_parallelism_input(self._last_provider, family)

    def _machine_warning(self) -> str:
        fallback = (
            "Experimental: endpoint não oficial, sem chave/modelo; limites e bloqueios remotos."
        )
        try:
            provider = str(self.query_one("#provider", Select).value)
        except Exception:
            return fallback
        try:
            description = get_provider_description(provider, "machine_translation")
        except ProviderDiscoveryError:
            return fallback
        if not description.experimental_warning:
            return fallback
        return f"Experimental: {description.experimental_warning}"

    def _current_family(self) -> str:
        family_select = self.query_one("#family", Select)
        if family_select.value is not None and family_select.value != Select.NULL:
            return str(family_select.value)
        cfg = self.tradutor_app.env.config
        return cfg.family if cfg else "llm"

    def _get_saved_model(self, provider_name: str) -> str | None:
        config = self.tradutor_app.env.config
        if not config:
            return None
        provider_cfg = config.providers.get(provider_name)
        if provider_cfg and provider_cfg.model:
            return provider_cfg.model
        if provider_name == config.provider:
            return config.active_model
        return None

    def _save_current_provider_state(self, provider_name: str) -> None:
        if not provider_name or self._current_family() == "machine_translation":
            return
        try:
            model_select = self.query_one("#model-select", Select)
            model_input = self.query_one("#model", Input)
        except Exception:
            return

        manual_active = model_input.display
        self._manual_input_active[provider_name] = manual_active

        if manual_active:
            self._selected_models[provider_name] = model_input.value.strip()
        else:
            if model_select.value is not None and model_select.value != Select.NULL:
                self._selected_models[provider_name] = str(model_select.value)

    def _update_model_widgets(self, provider_name: str) -> None:
        model_select = self.query_one("#model-select", Select)
        model_input = self.query_one("#model", Input)

        if self._current_family() == "machine_translation":
            model_select.display = False
            model_input.display = False
            model_select.disabled = True
            return

        is_manual = self._manual_input_active.get(provider_name, False)
        selected_model = self._selected_models.get(provider_name)
        available = self._provider_models.get(provider_name, [])

        if not selected_model:
            saved_model = self._get_saved_model(provider_name)
            if saved_model:
                selected_model = saved_model
                available = [saved_model]
                self._selected_models[provider_name] = selected_model
                self._provider_models[provider_name] = available

        if is_manual:
            model_select.display = False
            model_input.display = True
            model_input.value = selected_model or ""
        else:
            model_select.display = True
            model_input.display = False
            if selected_model and available:
                model_select.disabled = False
                model_select.prompt = "Selecione o modelo"
                model_select.set_options([(m, m) for m in available])
                model_select.value = selected_model
            else:
                model_select.disabled = True
                model_select.set_options([])
                model_select.clear()
                model_select.prompt = "Realize o teste de conexao para listar modelos..."

    @on(Select.Changed)
    def _on_select_changed(self, event: Select.Changed) -> None:
        if event.value != event.select.value:
            return
        if event.select.id == "family":
            if event.value is not None:
                self._on_family_changed(str(event.value))
        elif event.select.id == "provider":
            if event.value is not None:
                new_provider = str(event.value)
                if self._last_provider and self._last_provider != new_provider:
                    self._clear_connection()
                    self._save_current_provider_state(self._last_provider)
                self._last_provider = new_provider
                self._update_model_widgets(new_provider)
                self._update_key_hint(new_provider)
                self._apply_family_visibility()
                self._update_parallelism_hint(new_provider)
                self._clamp_parallelism_input(new_provider)
        elif event.select.id == "model-select":
            provider_name = str(self.query_one("#provider", Select).value)
            if event.value is not None and event.value != Select.NULL:
                self._selected_models[provider_name] = str(event.value)
        elif event.select.id == "target-select":
            inp = self.query_one("#target", Input)
            if event.value == "outro":
                inp.display = True
                inp.focus()
            else:
                inp.display = False
                if event.value is not None:
                    inp.value = str(event.value)

    @on(Input.Changed)
    def _on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "model":
            provider_name = str(self.query_one("#provider", Select).value)
            self._selected_models[provider_name] = event.value.strip()

    def _key_hint(self, provider_name: str | None = None) -> str:
        p = provider_name
        if p is None:
            try:
                p = str(self.query_one("#provider", Select).value)
            except Exception:
                p = (
                    self.tradutor_app.env.config.provider
                    if self.tradutor_app.env.config
                    else "deepseek"
                )
        has_key = bool(self.tradutor_app.chain().get(self.tradutor_app.key_name_for(p)))
        if has_key:
            return "Ja existe uma chave configurada (variavel de ambiente ou cofre)."
        return "Sem chave configurada. Obtenha uma no painel do provedor."

    def _update_key_hint(self, provider_name: str) -> None:
        try:
            hint = self.query_one("#key-hint", Static)
        except Exception:
            return
        hint.update(self._key_hint(provider_name))

    def _max_parallelism_limit(
        self, provider_id: str | None = None, family: str | None = None
    ) -> int:
        f = family or self._current_family()
        p = provider_id
        if p is None:
            try:
                p = str(self.query_one("#provider", Select).value)
            except Exception:
                p = (
                    self.tradutor_app.env.config.provider
                    if self.tradutor_app.env.config
                    else "deepseek"
                )
        try:
            desc = get_provider_description(p, f)
            return min(20, desc.capabilities.max_concurrency)
        except ProviderDiscoveryError:
            return 20

    def _update_parallelism_hint(
        self, provider_name: str | None = None, family: str | None = None
    ) -> None:
        try:
            hint_widget = self.query_one("#parallelism-hint", Static)
        except Exception:
            return
        limit = self._max_parallelism_limit(provider_name, family)
        hint_widget.update(
            f"Limite máximo para este provedor: {limit} conexões simultâneas (máximo global 20)."
        )

    def _clamp_parallelism_input(
        self, provider_name: str | None = None, family: str | None = None
    ) -> None:
        limit = self._max_parallelism_limit(provider_name, family)
        try:
            p_input = self.query_one("#parallelism", Input)
            val = int(p_input.value.strip())
            if val > limit:
                p_input.value = str(limit)
        except Exception:
            pass

    @work(thread=True, name="teste-conexao", exit_on_error=False)
    def _do_test(
        self, key: str | None, provider_name: str, model_name: str, family: str
    ) -> ConnectionResult:
        if self.tradutor_app.env.provider_factory is not None:
            provider_inst = self.tradutor_app.build_provider(
                key_override=key,
                provider_name=provider_name,
                model_name=model_name,
                family=family,
            )
            test_fn = getattr(provider_inst, "test_connection", None)
            if callable(test_fn):
                return cast(ConnectionResult, test_fn())
            return ConnectionResult(ok=True, message="Provedor mock operacional")

        config = self.tradutor_app.env.config
        provider_config = config.providers.get(provider_name) if config else None
        base_url = None
        if provider_config and provider_config.profile_ref:
            base_url = self.tradutor_app.profile_url(provider_name)
            if not base_url:
                return ConnectionResult(False, "Endereço indisponível no cofre.")
        elif provider_config:
            base_url = provider_config.base_url
        else:
            from tradutor.providers import DEFAULT_BASE_URL

            base_url = (
                "https://api.deepseek.com"
                if provider_name == "deepseek"
                else "https://openrouter.ai/api/v1"
                if provider_name == "openrouter"
                else DEFAULT_BASE_URL
            )

        delay_seconds = None
        timeout = None
        if family == "machine_translation" and config:
            limits = config.machine_translation
            delay_seconds = limits.delay_seconds
            timeout = limits.timeout_seconds

        return test_provider_connection(
            provider_name,
            family,
            key_override=key,
            secret_store=self.tradutor_app.chain(),
            base_url=base_url,
            model=model_name,
            key_name=self.tradutor_app.key_name_for(provider_name),
            timeout=timeout,
            delay_seconds=delay_seconds,
        )

    @on(Worker.StateChanged)
    def _on_test_done(self, event: Worker.StateChanged) -> None:
        if event.worker is not self._connection_worker:
            return
        label = self.query_one("#test-result", Static)
        if event.state is WorkerState.SUCCESS:
            result = cast(ConnectionResult, event.worker.result)
            if result is None:
                return
            message = result.message
            if result.models:
                message += f": {', '.join(result.models[:3])}"
            label.update(("OK " if result.ok else "FALHA ") + message)

            if result.ok:
                if self._current_family() == "machine_translation":
                    return
                provider_name = str(self.query_one("#provider", Select).value)
                model_select = self.query_one("#model-select", Select)
                model_input = self.query_one("#model", Input)

                if result.models:
                    current_model = self._get_current_model_value()
                    model_select.display = True
                    model_input.display = False
                    model_select.disabled = False
                    model_select.prompt = "Selecione o modelo"

                    available = list(result.models)
                    config = self.tradutor_app.env.config
                    profile = config.providers.get(provider_name) if config else None
                    if (
                        profile
                        and profile.profile_ref
                        and current_model
                        and current_model not in available
                    ):
                        available.insert(0, current_model)
                        label.update(message + " • Mantido o modelo manual, ausente da lista.")
                    self._provider_models[provider_name] = available
                    model_select.set_options([(m, m) for m in available])

                    if current_model in available:
                        model_select.value = current_model
                        self._selected_models[provider_name] = current_model
                    else:
                        model_select.value = available[0]
                        self._selected_models[provider_name] = available[0]
                    self._manual_input_active[provider_name] = False
                else:
                    model_select.display = False
                    model_input.display = True
                    self._manual_input_active[provider_name] = True
                    model_input.focus()
        elif event.state is WorkerState.ERROR:
            error = event.worker.error
            label.update(f"FALHA ao testar: {error}")

    def _get_current_model_value(self) -> str:
        model_select = self.query_one("#model-select", Select)
        model_input = self.query_one("#model", Input)
        if (
            model_select.display
            and model_select.value is not None
            and model_select.value != Select.NULL
        ):
            return str(model_select.value)
        return model_input.value.strip()

    def _typed_key(self) -> str | None:
        value = self.query_one("#key", Input).value.strip()
        return value or None

    def _parallelism(self) -> int | None:
        try:
            value = int(self.query_one("#parallelism", Input).value.strip())
        except ValueError:
            return None
        return value if value >= 1 else None

    def _clear_connection(self) -> None:
        self._connection_worker = None
        self.query_one("#test-result", Static).update("")
        self.query_one("#key", Input).value = ""

    def _profile_saved(self, name: str | None) -> None:
        if not name:
            return
        self._clear_connection()
        picker = self.query_one("#provider", Select)
        if self._last_provider and self._last_provider != name:
            self._save_current_provider_state(self._last_provider)
        with picker.prevent(Select.Changed):
            picker.set_options(self._provider_options("llm"))
            picker.value = name
        self._last_provider = name
        self._selected_models.pop(name, None)
        self._provider_models.pop(name, None)
        self._update_model_widgets(name)
        self._update_key_hint(name)
        self._apply_family_visibility()
        self._clamp_parallelism_input(name)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id in {"add-profile", "edit-profile"}:
            current = str(self.query_one("#provider", Select).value)
            profile = current if event.button.id == "edit-profile" else ""
            self.app.push_screen(ProfileScreen(profile), self._profile_saved)
        elif event.button.id == "test":
            self._run_test()
        elif event.button.id == "save":
            self._save()
        elif event.button.id == "back":
            self.app.pop_screen()
        elif event.button.id == "check-now":
            from tradutor.infra.updater import is_frozen_windows

            if not is_frozen_windows():
                self.notify(
                    "A verificação de atualizações só está disponível no executável Windows compilado.",
                    severity="warning",
                )
                return

            self.notify("Buscando atualizações...")
            self._check_update_now()

    @work(thread=True, name="check-update-now", exit_on_error=False)
    def _check_update_now(self) -> dict[str, Any] | None:
        from tradutor import __version__
        from tradutor.infra.updater import check_for_update

        return check_for_update(__version__, propagate_errors=True)

    @on(Worker.StateChanged)
    def _on_update_now_done(self, event: Worker.StateChanged) -> None:
        if event.worker.name != "check-update-now":
            return
        if event.state is WorkerState.SUCCESS:
            result = cast(dict[str, Any] | None, event.worker.result)
            if result:
                from tradutor.tui.screens.update import UpdateModal

                self.app.push_screen(UpdateModal(result))
            else:
                self.notify(
                    "Nenhuma atualização disponível ou você já está na versão mais recente.",
                    severity="information",
                )
        elif event.state is WorkerState.ERROR:
            self.notify("Falha ao consultar atualizações. Verifique sua conexão.", severity="error")

    def _run_test(self) -> None:
        label = self.query_one("#test-result", Static)
        label.update("testando conexao...")
        provider_name = str(self.query_one("#provider", Select).value)
        model_name = self._get_current_model_value()
        self._connection_worker = self._do_test(
            self._typed_key(), provider_name, model_name, self._current_family()
        )

    def _save(self) -> None:
        family = self._current_family()
        provider_select = self.query_one("#provider", Select)
        provider = provider_select.value
        if provider is None or provider == Select.BLANK:
            self.notify("O provedor é obrigatório", severity="error")
            return

        max_limit = self._max_parallelism_limit(str(provider), family)
        parallelism = self._parallelism()
        if parallelism is None or parallelism < 1 or parallelism > max_limit:
            self.notify(
                f"Paralelismo deve ser um número inteiro entre 1 e {max_limit}",
                severity="error",
            )
            return

        config = self.tradutor_app.env.config
        assert config is not None
        config.update.auto_check = self.query_one("#auto-check", Checkbox).value

        if family == "machine_translation":
            model = ""
        else:
            model = self._get_current_model_value()
            if not model:
                self.notify("O modelo é obrigatório", severity="error")
                return
            key = self._typed_key()
            if key:
                self.tradutor_app.save_key(key, str(provider))
        self.tradutor_app.save_settings(
            provider=str(provider),
            model=model,
            source=self.query_one("#source", Input).value.strip() or "auto",
            target=self.query_one("#target", Input).value.strip() or "pt-BR",
            policy=str(self.query_one("#policy", Select).value),
            parallelism=parallelism,
            family=family,
        )
        self.notify("Configuracao salva")
        self.app.pop_screen()
