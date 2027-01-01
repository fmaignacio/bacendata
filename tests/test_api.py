"""
Testes da API REST FastAPI.

Usa httpx.AsyncClient + respx para mockar as chamadas à API do BACEN.
Webhook e auth usam SQLite em memória para testar persistência.
"""

from unittest.mock import patch

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from bacendata.api.app import create_app
from bacendata.wrapper import cache
from bacendata.wrapper.bacen_sgs import BASE_URL, ULTIMOS_URL

# ============================================================================
# Fixtures
# ============================================================================

DB_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture(autouse=True)
def desativar_cache():
    """Garante cache desativado em todos os testes da API."""
    cache._ativo = False
    cache._conn = None
    yield
    cache._ativo = False
    cache._conn = None


@pytest.fixture
def app():
    """Cria app FastAPI para testes com SQLite em memória."""
    with (
        patch("bacendata.api.app.settings") as mock_settings,
        patch("bacendata.api.routes.webhook.settings", mock_settings),
        patch("bacendata.services.email.settings", mock_settings),
    ):
        mock_settings.app_name = "BacenData API"
        mock_settings.app_version = "0.2.0"
        mock_settings.rate_limit_free = 100
        mock_settings.rate_limit_pro = 10_000
        mock_settings.cache_ativo = False
        mock_settings.sentry_dsn = None
        mock_settings.cors_origins = "https://bacendata.com,https://www.bacendata.com"
        mock_settings.database_url = DB_URL
        mock_settings.stripe_webhook_secret = None
        mock_settings.stripe_price_pro = "price_test_pro"
        mock_settings.stripe_price_enterprise = "price_test_enterprise"
        mock_settings.resend_api_key = None
        mock_settings.resend_from_email = "BacenData <noreply@bacendata.com>"
        application = create_app()
        yield application


@pytest.fixture
def client(app):
    """Client síncrono para testes (lifespan inicializa o DB)."""
    with TestClient(app, raise_server_exceptions=True) as c:
        yield c


def _mock_dados_sgs(codigo: int, dados: list) -> None:
    """Helper: configura mock para endpoint SGS."""
    url = BASE_URL.format(codigo=codigo)
    respx.get(url).mock(return_value=httpx.Response(200, json=dados))


def _mock_dados_ultimos(codigo: int, n: int, dados: list) -> None:
    """Helper: configura mock para endpoint últimos N."""
    url = ULTIMOS_URL.format(codigo=codigo, n=n)
    respx.get(url).mock(return_value=httpx.Response(200, json=dados))


DADOS_SELIC = [
    {"data": "02/01/2024", "valor": "11.65"},
    {"data": "03/01/2024", "valor": "11.65"},
    {"data": "04/01/2024", "valor": "11.65"},
]

DADOS_IPCA = [
    {"data": "01/01/2024", "valor": "0.42"},
    {"data": "01/02/2024", "valor": "0.83"},
]


# ============================================================================
# Testes do Health Check
# ============================================================================


class TestHealthCheck:
    def test_health_ok(self, client: TestClient) -> None:
        """Health check retorna status ok."""
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["servico"] == "BacenData API"
        assert "versao" in data

    def test_health_sem_rate_limit(self, client: TestClient) -> None:
        """Health check não é afetado por rate limiting."""
        for _ in range(5):
            response = client.get("/health")
            assert response.status_code == 200


# ============================================================================
# Testes de inicialização e CORS
# ============================================================================


class TestInicializacao:
    def test_sobe_com_sentry_configurado(self) -> None:
        """A API deve iniciar com um DSN do Sentry (falhava com sentry-sdk 3.x)."""
        import sentry_sdk

        dsn = "https://0123456789abcdef0123456789abcdef@o0.ingest.sentry.io/0"
        try:
            with patch("bacendata.api.app.settings.sentry_dsn", dsn):
                assert create_app() is not None
        finally:
            sentry_sdk.init()  # desliga o Sentry para os demais testes


class TestCORS:
    ORIGEM = "https://bacendata.com"

    def test_preflight_do_dashboard(self, client: TestClient) -> None:
        """O navegador pode enviar X-API-Key a partir do bacendata.com."""
        response = client.options(
            "/api/v1/me",
            headers={
                "Origin": self.ORIGEM,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "X-API-Key",
            },
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == self.ORIGEM
        assert "x-api-key" in response.headers["access-control-allow-headers"].lower()
        assert "x-ratelimit-limit" not in response.headers  # preflight não consome cota

    def test_resposta_liberada_para_o_site(self, client: TestClient) -> None:
        """Respostas ao site trazem o cabeçalho de CORS."""
        response = client.get("/api/v1/me", headers={"Origin": self.ORIGEM})
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == self.ORIGEM

    def test_erro_429_tambem_tem_cors(self, client: TestClient) -> None:
        """O site consegue ler a mensagem de limite excedido."""
        with patch("bacendata.api.middleware.rate_limit.settings.rate_limit_free", 0):
            response = client.get("/api/v1/me", headers={"Origin": self.ORIGEM})
        assert response.status_code == 429
        assert response.headers["access-control-allow-origin"] == self.ORIGEM

    def test_outra_origem_nao_liberada(self, client: TestClient) -> None:
        """Outros sites não recebem permissão."""
        response = client.get("/api/v1/me", headers={"Origin": "https://exemplo.com"})
        assert "access-control-allow-origin" not in response.headers


# ============================================================================
# Testes de consulta de série
# ============================================================================


class TestGetSerie:
    @respx.mock
    def test_get_serie_por_codigo(self, client: TestClient) -> None:
        """GET /api/v1/series/{codigo} retorna dados da série."""
        _mock_dados_sgs(11, DADOS_SELIC)

        response = client.get("/api/v1/series/11?start=2024-01-01&end=2024-12-31")
        assert response.status_code == 200

        data = response.json()
        assert data["codigo"] == 11
        assert data["total"] == 3
        assert len(data["dados"]) == 3
        assert data["dados"][0]["valor"] == 11.65

    @respx.mock
    def test_get_serie_por_nome(self, client: TestClient) -> None:
        """GET /api/v1/series/selic retorna dados usando nome do catálogo."""
        _mock_dados_sgs(11, DADOS_SELIC)

        response = client.get("/api/v1/series/selic?start=2024-01-01&end=2024-12-31")
        assert response.status_code == 200

        data = response.json()
        assert data["codigo"] == 11
        assert data["nome"] == "Selic diária"

    @respx.mock
    def test_get_serie_com_last(self, client: TestClient) -> None:
        """GET /api/v1/series/{codigo}?last=N retorna últimos N valores."""
        _mock_dados_ultimos(433, 2, DADOS_IPCA)

        response = client.get("/api/v1/series/433?last=2")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 2
        assert data["codigo"] == 433

    @respx.mock
    def test_get_serie_nao_encontrada(self, client: TestClient) -> None:
        """Série inexistente retorna 404."""
        url = BASE_URL.format(codigo=99999)
        respx.get(url).mock(return_value=httpx.Response(404, text="Série não encontrada"))

        response = client.get("/api/v1/series/99999?start=2024-01-01&end=2024-12-31")
        assert response.status_code == 404

    def test_get_serie_nome_invalido(self, client: TestClient) -> None:
        """Nome inexistente retorna 400."""
        response = client.get("/api/v1/series/serie_inexistente?start=2024-01-01&end=2024-12-31")
        assert response.status_code == 400

    @respx.mock
    def test_get_serie_retorna_info_catalogo(self, client: TestClient) -> None:
        """Série do catálogo inclui nome, periodicidade e unidade."""
        _mock_dados_sgs(11, DADOS_SELIC)

        response = client.get("/api/v1/series/11?start=2024-01-01&end=2024-12-31")
        data = response.json()

        assert data["nome"] == "Selic diária"
        assert data["periodicidade"] == "diária"
        assert data["unidade"] == "% a.d."


# ============================================================================
# Testes de metadados
# ============================================================================


class TestMetadata:
    @respx.mock
    def test_get_metadata(self, client: TestClient) -> None:
        """GET /api/v1/series/{codigo}/metadata retorna metadados."""
        # Mock do endpoint ultimos/1 (validação)
        ultimos_url = ULTIMOS_URL.format(codigo=433, n=1)
        respx.get(ultimos_url).mock(return_value=httpx.Response(200, json=DADOS_IPCA[:1]))

        # Mock do endpoint de metadados
        meta_url = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.433"
        respx.get(meta_url).mock(
            return_value=httpx.Response(
                200,
                json={
                    "nomeCompleto": "IPCA - Variação mensal",
                    "unidadePadrao": {"nome": "% a.m."},
                    "periodicidade": {"nome": "Mensal"},
                    "gestorProprietario": {"nome": "IBGE"},
                    "dataInicio": "01/01/1980",
                    "dataFim": "01/01/2025",
                },
            )
        )

        response = client.get("/api/v1/series/433/metadata")
        assert response.status_code == 200

        data = response.json()
        assert data["codigo"] == 433
        assert data["nome"] == "IPCA - Variação mensal"
        assert data["periodicidade"] == "Mensal"


# ============================================================================
# Testes do catálogo
# ============================================================================


class TestCatalogo:
    def test_listar_catalogo(self, client: TestClient) -> None:
        """GET /api/v1/catalogo retorna todas as séries."""
        response = client.get("/api/v1/catalogo")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 16
        assert len(data["series"]) == 16

        # Verificar que Selic está na lista
        codigos = [s["codigo"] for s in data["series"]]
        assert 11 in codigos
        assert 433 in codigos

    def test_search_catalogo_por_nome(self, client: TestClient) -> None:
        """GET /api/v1/catalogo/search?q=selic retorna séries com 'selic'."""
        response = client.get("/api/v1/catalogo/search?q=selic")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] >= 1
        codigos = [s["codigo"] for s in data["series"]]
        assert 11 in codigos

    def test_search_catalogo_por_alias(self, client: TestClient) -> None:
        """Busca por alias funciona."""
        response = client.get("/api/v1/catalogo/search?q=dolar")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] >= 1
        codigos = [s["codigo"] for s in data["series"]]
        assert 1 in codigos

    def test_search_catalogo_sem_resultado(self, client: TestClient) -> None:
        """Busca sem resultado retorna lista vazia."""
        response = client.get("/api/v1/catalogo/search?q=xyzabc123")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 0
        assert data["series"] == []

    def test_catalogo_inclui_aliases(self, client: TestClient) -> None:
        """Séries do catálogo incluem aliases."""
        response = client.get("/api/v1/catalogo")
        data = response.json()

        # Encontrar Selic
        selic = next(s for s in data["series"] if s["codigo"] == 11)
        assert "selic" in selic["aliases"]
        assert "selic_diaria" in selic["aliases"]


# ============================================================================
# Testes do bulk
# ============================================================================


class TestBulk:
    @respx.mock
    def test_bulk_request(self, client: TestClient) -> None:
        """POST /api/v1/series/bulk retorna múltiplas séries."""
        _mock_dados_sgs(11, DADOS_SELIC)
        _mock_dados_sgs(433, DADOS_IPCA)

        body = {
            "series": [
                {"codigo": 11, "nome": "Selic"},
                {"codigo": 433, "nome": "IPCA"},
            ],
            "start": "2024-01-01",
            "end": "2024-12-31",
        }

        response = client.post("/api/v1/series/bulk", json=body)
        assert response.status_code == 200

        data = response.json()
        assert data["total_series"] == 2
        assert len(data["series"]) == 2

        # Verificar dados individuais
        selic = next(s for s in data["series"] if s["codigo"] == 11)
        ipca = next(s for s in data["series"] if s["codigo"] == 433)
        assert selic["total"] == 3
        assert ipca["total"] == 2

    @respx.mock
    def test_bulk_com_last(self, client: TestClient) -> None:
        """Bulk com last retorna últimos N valores."""
        _mock_dados_ultimos(11, 3, DADOS_SELIC)
        _mock_dados_ultimos(433, 3, DADOS_IPCA)

        body = {
            "series": [
                {"codigo": 11},
                {"codigo": 433},
            ],
            "last": 3,
        }

        response = client.post("/api/v1/series/bulk", json=body)
        assert response.status_code == 200
        assert response.json()["total_series"] == 2

    def test_bulk_vazio(self, client: TestClient) -> None:
        """Bulk com lista vazia retorna 422."""
        body = {"series": []}
        response = client.post("/api/v1/series/bulk", json=body)
        assert response.status_code == 422

    def test_bulk_maximo_20(self, client: TestClient) -> None:
        """Bulk com mais de 20 séries retorna 422."""
        body = {
            "series": [{"codigo": i} for i in range(21)],
            "start": "2024-01-01",
        }
        response = client.post("/api/v1/series/bulk", json=body)
        assert response.status_code == 422


# ============================================================================
# Testes de autenticação
# ============================================================================


class TestAuth:
    def test_acesso_sem_api_key(self, client: TestClient) -> None:
        """Sem API keys configuradas, acesso livre."""
        response = client.get("/api/v1/catalogo")
        assert response.status_code == 200

    @respx.mock
    def test_rate_limit_headers(self, client: TestClient) -> None:
        """Respostas incluem headers de rate limit."""
        _mock_dados_sgs(11, DADOS_SELIC)

        response = client.get("/api/v1/series/11?start=2024-01-01&end=2024-12-31")
        assert "X-RateLimit-Limit" in response.headers
        assert "X-RateLimit-Remaining" in response.headers


# ============================================================================
# Testes de erro
# ============================================================================


class TestErros:
    @respx.mock
    def test_bacen_api_timeout(self, client: TestClient) -> None:
        """Timeout na API do BACEN retorna 502."""
        url = BASE_URL.format(codigo=11)
        respx.get(url).mock(side_effect=httpx.ConnectTimeout("timeout"))

        response = client.get("/api/v1/series/11?start=2024-01-01&end=2024-12-31")
        assert response.status_code == 502

    @respx.mock
    def test_bacen_api_500(self, client: TestClient) -> None:
        """Erro 500 do BACEN retorna 502."""
        url = BASE_URL.format(codigo=11)
        respx.get(url).mock(return_value=httpx.Response(500, text="Internal Server Error"))

        response = client.get("/api/v1/series/11?start=2024-01-01&end=2024-12-31")
        assert response.status_code == 502


# ============================================================================
# Testes do Webhook Stripe + PostgreSQL
# ============================================================================


class TestWebhookStripe:
    def _checkout_event(self, email="user@example.com", price_id="price_test_pro"):
        """Helper: cria evento checkout.session.completed do Stripe."""
        return {
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_test_123",
                    "customer_email": email,
                    "line_items": {"data": [{"price": {"id": price_id}}]},
                    "metadata": {},
                }
            },
        }

    def test_webhook_checkout_gera_api_key(self, client: TestClient) -> None:
        """Webhook de checkout gera API key e salva no banco."""
        event = self._checkout_event()
        response = client.post("/webhook/stripe", json=event)
        assert response.status_code == 200

        data = response.json()
        assert data["status"] == "ok"
        assert data["plano"] == "pro"
        assert data["email"] == "user@example.com"
        assert data["api_key"].startswith("bcd_")
        assert len(data["api_key"]) == 52  # "bcd_" + 48 hex chars
        assert data["email_enviado"] is False  # Resend não configurado nos testes

    def test_webhook_enterprise(self, client: TestClient) -> None:
        """Webhook com price enterprise retorna plano enterprise."""
        event = self._checkout_event(price_id="price_test_enterprise")
        response = client.post("/webhook/stripe", json=event)
        assert response.status_code == 200
        assert response.json()["plano"] == "enterprise"

    def test_webhook_persiste_key_no_db(self, client: TestClient) -> None:
        """API key é salva no banco de dados e pode ser consultada."""
        event = self._checkout_event(email="teste@bacendata.com")
        response = client.post("/webhook/stripe", json=event)
        api_key = response.json()["api_key"]

        # Verificar que a key funciona para autenticação via DB
        response2 = client.get("/api/v1/catalogo", headers={"X-API-Key": api_key})
        assert response2.status_code == 200

    def test_webhook_key_invalida_retorna_401(self, client: TestClient) -> None:
        """API key inexistente retorna 401 quando DB tem keys."""
        # Cria uma key válida para que o sistema tenha keys no banco
        event = self._checkout_event()
        client.post("/webhook/stripe", json=event)

        # Tenta com key inválida
        response = client.get(
            "/api/v1/catalogo", headers={"X-API-Key": "bcd_chave_invalida_000000000000"}
        )
        assert response.status_code == 401

    def test_webhook_ignora_outros_eventos(self, client: TestClient) -> None:
        """Eventos que não são checkout são ignorados."""
        event = {"type": "payment_intent.succeeded", "data": {"object": {}}}
        response = client.post("/webhook/stripe", json=event)
        assert response.status_code == 200
        assert response.json()["status"] == "ignored"

    def test_webhook_envia_email_quando_resend_configurado(self, client: TestClient) -> None:
        """Webhook envia email via Resend quando API key está configurada."""
        from bacendata.services import email as email_mod

        event = self._checkout_event(email="cliente@test.com")

        # Ativar resend temporariamente e mockar o envio
        email_mod.settings.resend_api_key = "re_test_123"
        with patch.object(email_mod.resend.Emails, "send") as mock_send:
            response = client.post("/webhook/stripe", json=event)

        # Restaurar
        email_mod.settings.resend_api_key = None

        assert response.status_code == 200
        data = response.json()
        assert data["email_enviado"] is True
        mock_send.assert_called_once()

        call_args = mock_send.call_args[0][0]
        assert call_args["to"] == ["cliente@test.com"]
        assert "API Key" in call_args["subject"]

    def test_webhook_payload_invalido(self, client: TestClient) -> None:
        """Payload inválido retorna 400."""
        response = client.post(
            "/webhook/stripe",
            content=b"not json",
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 400


# ============================================================================
# Testes do Dashboard do Usuário
# ============================================================================


class TestDashboard:
    def _criar_api_key(self, client: TestClient, email: str = "dash@test.com") -> str:
        """Helper: cria API key via webhook e retorna a key."""
        event = {
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_dash_123",
                    "customer_email": email,
                    "line_items": {"data": [{"price": {"id": "price_test_pro"}}]},
                    "metadata": {},
                }
            },
        }
        response = client.post("/webhook/stripe", json=event)
        return response.json()["api_key"]

    def test_me_sem_api_key(self, client: TestClient) -> None:
        """GET /api/v1/me sem API key retorna acesso anônimo."""
        response = client.get("/api/v1/me")
        assert response.status_code == 200
        data = response.json()
        assert data["autenticado"] is False
        assert data["plano"] == "free"

    def test_me_com_api_key(self, client: TestClient) -> None:
        """GET /api/v1/me com API key retorna dados do usuário."""
        api_key = self._criar_api_key(client)
        response = client.get("/api/v1/me", headers={"X-API-Key": api_key})
        assert response.status_code == 200

        data = response.json()
        assert data["autenticado"] is True
        assert data["plano"] == "pro"
        assert data["email"] == "dash@test.com"
        assert data["ativo"] is True
        assert "uso" in data
        assert data["uso"]["hoje"] >= 0
        assert data["uso"]["limite_diario"] == 10_000

    def test_me_api_key_preview(self, client: TestClient) -> None:
        """GET /api/v1/me mostra preview parcial da API key."""
        api_key = self._criar_api_key(client)
        response = client.get("/api/v1/me", headers={"X-API-Key": api_key})
        data = response.json()
        assert "api_key_preview" in data
        assert data["api_key_preview"].startswith(api_key[:8])
        assert data["api_key_preview"].endswith(api_key[-4:])

    def test_me_api_key_invalida(self, client: TestClient) -> None:
        """GET /api/v1/me com key inválida retorna 401."""
        # Primeiro cria uma key para que o sistema tenha keys no banco
        self._criar_api_key(client)
        response = client.get(
            "/api/v1/me", headers={"X-API-Key": "bcd_chave_invalida_000000000000"}
        )
        assert response.status_code == 401

    def test_usage_sem_api_key(self, client: TestClient) -> None:
        """GET /api/v1/usage sem API key retorna mensagem informativa."""
        response = client.get("/api/v1/usage")
        assert response.status_code == 200
        data = response.json()
        assert data["autenticado"] is False

    def test_usage_com_api_key(self, client: TestClient) -> None:
        """GET /api/v1/usage com API key retorna estatísticas de uso."""
        api_key = self._criar_api_key(client)

        # Fazer algumas requisições para gerar uso
        response = client.get("/api/v1/catalogo", headers={"X-API-Key": api_key})
        assert response.status_code == 200

        response = client.get("/api/v1/usage", headers={"X-API-Key": api_key})
        assert response.status_code == 200

        data = response.json()
        assert data["autenticado"] is True
        assert data["plano"] == "pro"
        assert "uso" in data
        assert "hoje" in data["uso"]
        assert "ultimos_7_dias" in data["uso"]
        assert "ultimos_30_dias" in data["uso"]
        assert "top_endpoints" in data
        assert "uso_diario" in data

    def test_usage_top_endpoints(self, client: TestClient) -> None:
        """GET /api/v1/usage mostra top endpoints mais usados."""
        api_key = self._criar_api_key(client)

        # Gerar uso em diferentes endpoints
        client.get("/api/v1/catalogo", headers={"X-API-Key": api_key})
        client.get("/api/v1/catalogo", headers={"X-API-Key": api_key})
        client.get("/api/v1/catalogo/search?q=selic", headers={"X-API-Key": api_key})

        response = client.get("/api/v1/usage", headers={"X-API-Key": api_key})
        data = response.json()

        assert len(data["top_endpoints"]) >= 1
        for ep in data["top_endpoints"]:
            assert "endpoint" in ep
            assert "total" in ep
