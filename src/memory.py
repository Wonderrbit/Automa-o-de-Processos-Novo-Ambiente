"""Memória de sessão Redis para o extrator multimodal.

O Redis guarda o estado de sessão/resultado estruturado por
``sha256(pdf):pagina:modelo`` com TTL, evitando reprocessar a mesma imagem.
Supabase guarda os metadados permanentes da sessão; o Redis é volátil por
design. Falha no Redis é avisada e degrada para cache em memória — nunca
gera dado inventado.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)


class SessionMemory:
    def __init__(self, url: str | None = None, ttl_segundos: int = 86400) -> None:
        self.url = url or os.getenv("REDIS_URL", "")
        self.ttl = ttl_segundos
        self._local: dict[str, str] = {}
        self._redis: Any = None
        self.degradado = False
        if self.url:
            try:
                import redis

                self._redis = redis.Redis.from_url(
                    self.url, socket_connect_timeout=2, socket_timeout=2, decode_responses=True
                )
                self._redis.ping()
                logger.info("Redis conectado para memória de sessão")
            except Exception as exc:  # noqa: BLE001 - fallback explícito e auditável
                self.degradado = True
                logger.warning("Redis indisponível (%s); usando cache local volátil", type(exc).__name__)
        else:
            self.degradado = True

    @staticmethod
    def chave(sha256_pdf: str, pagina: int, modelo: str) -> str:
        digest = hashlib.sha256(f"{sha256_pdf}:{pagina}:{modelo}".encode()).hexdigest()[:24]
        return f"n8n:price-case:sessao:{digest}"

    def ler(self, chave: str) -> dict[str, Any] | None:
        try:
            bruto = self._redis.get(chave) if self._redis else self._local.get(chave)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Falha ao ler sessão (%s)", type(exc).__name__)
            return None
        if not bruto:
            return None
        try:
            dado = json.loads(bruto)
            logger.info("Cache de sessão HIT: %s", chave)
            return dado
        except ValueError:
            logger.error("Sessão corrompida descartada: %s", chave)
            return None

    def gravar(self, chave: str, dados: dict[str, Any]) -> None:
        bruto = json.dumps(dados, ensure_ascii=False, default=str)
        try:
            if self._redis:
                self._redis.setex(chave, self.ttl, bruto)
            else:
                self._local[chave] = bruto
        except Exception as exc:  # noqa: BLE001
            self._local[chave] = bruto
            logger.warning("Falha ao gravar no Redis (%s); cache local usado", type(exc).__name__)
