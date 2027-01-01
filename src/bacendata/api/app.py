"""
bacendata.api.app
~~~~~~~~~~~~~~~~~~

Factory da aplicação FastAPI.

Uso:
    uvicorn bacendata.api.app:create_app --factory --reload --port 8000
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from bacendata.api.middleware.rate_limit import RateLimitMiddleware
from bacendata.api.routes import dashboard, health, series, webhook
from bacendata.core.config import settings
from bacendata.wrapper import cache

logger = logging.getLogger("bacendata")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Gerencia startup e shutdown da aplicação."""
    # Startup: inicializar banco de dados
    if settings.database_url:
        from bacendata.core.database import init_db

        await init_db(settings.database_url)
        logger.info("PostgreSQL conectado.")

    yield

    # Shutdown: fechar conexão com banco
    if settings.database_url:
        from bacendata.core.database import close_db

        await close_db()


def create_app() -> FastAPI:
    """Cria e configura a aplicação FastAPI."""

    # Sentry: rastreamento de erros em produção
    if settings.sentry_dsn:
        import sentry_sdk

        sentry_sdk.init(
            dsn=settings.sentry_dsn,
            traces_sample_rate=0.2,
            send_default_pii=False,
        )

    app = FastAPI(
        title=settings.app_name,
        description=(
            "API REST para acesso simplificado aos dados do Banco Central do Brasil (SGS).\n\n"
            "**Funcionalidades:**\n"
            "- Consulta de séries temporais por código ou nome\n"
            "- Paginação automática para consultas >10 anos\n"
            "- Catálogo de 16 séries populares com aliases\n"
            "- Consulta bulk de múltiplas séries\n"
            "- Rate limiting por API key\n\n"
            "**Planos:**\n"
            f"- Free: {settings.rate_limit_free} req/dia\n"
            f"- Pro: {settings.rate_limit_pro} req/dia\n"
        ),
        version=settings.app_version,
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    # Middleware
    app.add_middleware(RateLimitMiddleware)
    # CORS por último = camada mais externa: o preflight não consome cota e o 429 é legível no site
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_methods=["GET", "POST"],
        allow_headers=["X-API-Key", "Content-Type"],
    )

    # Rotas
    app.include_router(health.router)
    app.include_router(series.router)
    app.include_router(webhook.router)
    app.include_router(dashboard.router)

    # Ativar cache do wrapper se configurado
    if settings.cache_ativo:
        cache.ativar()
        logger.info("Cache local ativado para a API.")

    return app
