"""Perfis de chat com cofre em memória e HTTP interceptado."""

import asyncio
import json

import pytest
import respx
from textual.widgets import Button, Input, Select, Static

from tests.providers.test_openai_compat import block, chat_response
from tests.tui.test_app_flows import make_env, wait_for
from tradutor.domain import PromptContext
from tradutor.infra.config import load_config
from tradutor.tui.app import TradutorApp
from tradutor.tui.screens.profile import ProfileScreen, valid_base

BASE = "https://chat.example.org/v1"


@pytest.mark.parametrize(
    "url",
    [
        "http://remote.test",
        "http://usuario@localhost",
        "https://[",
        "https://a?key=test",
        "https://a:0",
        "https://a:bad",
        BASE + "/chat/completions",
    ],
)
def test_endereco_invalido(url):
    assert not valid_base(url)


@respx.mock
def test_cadastro_teste_edicao_e_traducao(tmp_path):
    env = make_env(tmp_path, key="original", provider_factory=None)
    app = TradutorApp(env=env)
    route = respx.get(BASE + "/models").respond(200, json={"data": [{"id": "texto"}]})

    async def run():
        async with app.run_test(size=(110, 50)) as pilot:
            await pilot.press("c")
            await pilot.pause()

            def field(name):
                return app.screen.query_one("#" + name, Input)

            async def press(name):
                app.screen.query_one("#" + name, Button).press()
                await pilot.pause()

            def status():
                return str(app.screen.query_one("#profile-result", Static).render())

            await press("add-profile")
            for name, value, hint in [
                ("id", "", "identificador"),
                ("id", "livros", "HTTPS"),
                ("url", BASE + "/", "modelo"),
                ("model", "texto", "chave"),
            ]:
                field("profile-" + name).value = value
                await pilot.pause()
                await press("profile-save")
                assert hint in status()
            assert field("profile-key").password
            field("profile-key").value = "segredo"
            await pilot.pause()
            await press("profile-test")
            await wait_for(pilot, lambda: "texto" in status())
            assert route.calls[0].request.headers["authorization"] == "Bearer segredo"
            assert "perfil-livros" not in env.config.providers
            await press("profile-save")
            assert not isinstance(app.screen, ProfileScreen)
            provider = app.screen.query_one("#provider", Select)
            assert provider.value == "perfil-livros"
            assert app.screen._get_current_model_value() == "texto"
            await press("add-profile")
            field("profile-id").value = "livros"
            await pilot.pause()
            await press("profile-save")
            assert "Já existe" in status()
            await press("profile-cancel")
            await press("edit-profile")
            assert field("profile-url").value == BASE
            assert not field("profile-key").value
            field("profile-url").value = "http://localhost:11434/v1"
            await pilot.pause()
            await press("profile-test")
            assert "chave" in status() and route.call_count == 1
            await pilot.press("escape")
            await press("edit-profile")
            field("profile-model").value = "outro"
            await pilot.pause()
            await press("profile-save")
            assert app.screen._get_current_model_value() == "outro"
            field("key").value = "rascunho"
            provider.value = "deepseek"
            await pilot.pause()
            assert field("key").value == ""
            provider.value = "perfil-livros"
            await pilot.pause()
            await press("save")
            assert env.config.provider == "perfil-livros"

    asyncio.run(run())
    raw = env.config_path.read_text()
    assert BASE not in raw and "segredo" not in raw and "rascunho" not in raw
    env.config = load_config(env.config_path)
    restarted = TradutorApp(env=env)
    assert restarted.has_key()
    assert env.chain.get("DEEPSEEK_API_KEY") == "original"
    chat = respx.post(BASE + "/chat/completions").respond(200, json=chat_response(["Olá"]))
    translated = restarted.build_provider().translate([block("Hello")], PromptContext())
    assert translated.texts == ("Olá",)
    request = chat.calls[0].request
    assert request.headers["authorization"] == "Bearer segredo"
    assert json.loads(request.content)["model"] == "outro"


def test_perfis_independentes_e_cofre_indisponivel(tmp_path):
    env = make_env(tmp_path, key="original", provider_factory=None)
    app = TradutorApp(env=env)
    app.save_profile("perfil-a", BASE, "texto", "um")
    app.save_profile("perfil-b", "http://127.0.0.1:9000/v1", "local", "dois")
    app.save_profile("perfil-a", BASE + "/nova", "modelo", "tres")
    assert env.chain.get(app.key_name_for("perfil-a")) == "tres"
    assert env.chain.get(app.key_name_for("perfil-b")) == "dois"
    assert app.profile_url("perfil-a") == BASE + "/nova"
    with pytest.raises(ValueError, match="reservado"):
        app.save_profile("deepseek", BASE, "texto", "um")
    env.key_backend = object()
    with pytest.raises(ValueError, match="Cofre"):
        app.save_profile("perfil-c", BASE, "texto", "um")
    assert "perfil-c" not in env.config.providers
    empty = make_env(tmp_path, config=load_config(env.config_path), provider_factory=None)
    with pytest.raises(ValueError, match="Endereço"):
        TradutorApp(env=empty).build_provider(provider_name="perfil-a")


@respx.mock
def test_falhas_e_resultado_atrasado(tmp_path):
    env = make_env(tmp_path, key="original", provider_factory=None)
    app = TradutorApp(env=env)
    app.save_profile("perfil-casa", BASE, "modelo", "privado")
    route = respx.get(BASE + "/models").respond(401)

    async def run():
        async with app.run_test(size=(110, 50)) as pilot:
            await pilot.press("c")
            await pilot.pause()
            screen = app.screen
            screen.query_one("#provider", Select).value = "perfil-casa"
            await pilot.pause()
            screen.query_one("#edit-profile", Button).press()
            await pilot.pause()
            modal = app.screen

            def status():
                return str(modal.query_one("#profile-result", Static).render())

            test = modal.query_one("#profile-test", Button)
            test.press()
            await wait_for(pilot, lambda: "401" in status())
            assert "privado" not in status()
            route.respond(404)
            test.press()
            await wait_for(pilot, lambda: "manualmente" in status())
            route.respond(200, json={"data": [{"id": "antigo"}]})
            worker = modal._check(BASE, "modelo", "privado", modal._revision - 1)
            await worker.wait()
            assert "antigo" not in status()
            route.respond(200, json=[])
            test.press()
            await wait_for(pilot, lambda: "Falha" in status())
            env.key_backend = object()
            modal.query_one("#profile-save", Button).press()
            await pilot.pause()
            assert "cofre" in status()
            await pilot.press("escape")
            screen.query_one("#key", Input).value = "nao-reutilizar"
            screen.query_one("#family", Select).value = "machine_translation"
            await pilot.pause()
            assert screen.query_one("#key", Input).value == ""
            assert not screen.query_one("#profile-buttons").display

    asyncio.run(run())


@respx.mock
def test_reabrir_e_consultar_modelos(tmp_path):
    env = make_env(tmp_path, key="original", provider_factory=None)
    app = TradutorApp(env=env)
    app.save_profile("perfil-biblioteca", BASE, "meu-modelo", "privado")
    env.config.provider = "perfil-biblioteca"
    route = respx.get(BASE + "/models").respond(200, json={"data": [{"id": "alternativo"}]})

    async def run():
        async with app.run_test(size=(96, 36)) as pilot:
            await pilot.press("c")
            await pilot.pause()
            screen = app.screen
            assert screen.query_one("#provider", Select).value == "perfil-biblioteca"
            screen.query_one("#test", Button).press()
            await wait_for(
                pilot,
                lambda: "alternativo" in str(screen.query_one("#test-result", Static).render()),
            )
            assert route.calls[0].request.headers["authorization"] == "Bearer privado"
            assert screen._get_current_model_value() == "meu-modelo"
            screen.query_one("#provider", Select).value = "deepseek"
            await pilot.pause()
            assert "alternativo" not in str(screen.query_one("#test-result", Static).render())

    asyncio.run(run())
