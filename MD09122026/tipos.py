"""Tradução dos tipos do INOA (setup\\Config\\tipos_inoa.json). Criado com o padrão na 1ª vez."""

import json
from pathlib import Path

from core import configuracoes as cfg
from . import parametros as P


def arquivo_tipos() -> Path:
    try:
        pasta = cfg.pasta("config")
    except KeyError:
        pasta = cfg.pasta_raiz() / "Config"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta / P.NOME_TIPOS


def garantir_tipos() -> Path:
    caminho = arquivo_tipos()
    if not caminho.exists():
        caminho.write_text(json.dumps({"tipos": P.TIPOS_PADRAO}, ensure_ascii=False, indent=2), encoding="utf-8")
    return caminho


def carregar_tipos() -> dict[str, str]:
    """{"interestpayment": "JUROS", ...} (chave em minúsculas). Arquivo com erro -> usa o padrão e avisa."""
    caminho = garantir_tipos()
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        tipos = dados.get("tipos", dados)
        mapa = {str(k).strip().lower(): str(v).strip().upper() for k, v in tipos.items()}
    except (ValueError, AttributeError) as exc:
        raise ValueError(f"{caminho.name} com erro de formato ({exc}). Corrija ou apague para recriar.") from None
    return mapa
