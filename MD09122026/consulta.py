"""Consultas do INOA no Athena: eventos do período e fluxo dos lastros dos ativos."""

import re
import unicodedata

import pandas as pd

from app.worker import Falha
from . import parametros as P
from ..aws.query_inoa import QUERY_INOA, QUERY_INOA_FLUXO

_SEGURO = re.compile(r"^[A-Z0-9]+$")


def _sem_acento(texto) -> str:
    t = unicodedata.normalize("NFKD", str(texto))
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", "_", t.strip().lower())


def executar_query(query: str) -> pd.DataFrame:
    """Roda a query pelo ODBC. A conexão é sempre fechada, mesmo com erro."""
    try:
        import pyodbc
    except ImportError:
        raise Falha("O pacote pyodbc não está instalado (pip install pyodbc).") from None
    conexao = None
    try:
        conexao = pyodbc.connect(f"DSN={P.DSN_ATHENA}", timeout=30)
        cursor = conexao.cursor()
        cursor.execute(query)
        colunas = [c[0] for c in cursor.description]
        linhas = cursor.fetchall()
        cursor.close()
        return pd.DataFrame.from_records(linhas, columns=colunas)
    except pyodbc.Error as exc:
        raise Falha(f"Erro no Athena (INOA): {exc}. Confira as credenciais na tela AWS.") from None
    finally:
        if conexao is not None:
            conexao.close()


def janela_posicao(data_inicial) -> tuple[pd.Timestamp, pd.Timestamp]:
    """D-7 a D-1 dias úteis ANBIMA da data inicial (mesma regra do SAC)."""
    from bizdays import Calendar

    cal = Calendar.load(name="ANBIMA")
    ontem = (pd.Timestamp(data_inicial).normalize() - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    d1 = pd.Timestamp(cal.preceding(ontem))
    d7 = pd.Timestamp(cal.offset(d1.strftime("%Y-%m-%d"), -(P.DIAS_UTEIS_POSICAO - 1)))
    return d7, d1


def buscar_eventos_inoa(ini: pd.Timestamp, fim: pd.Timestamp) -> pd.DataFrame:
    """Eventos do INOA no período, com colunas padronizadas:
    ativo, data (data original), efetivacao, tipo, atualizacao."""
    q = QUERY_INOA.replace("{data_de}", f"{ini:%Y-%m-%d}").replace("{data_ate}", f"{fim:%Y-%m-%d}")
    return normalizar_inoa(executar_query(q))


def normalizar_inoa(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [_sem_acento(c) for c in df.columns]
    nomes = {"codigo_instrumento": "ativo", "data_original": "data", "data_de_efetivacao": "efetivacao",
             "tipo": "tipo", "ultima_atualizacao": "atualizacao", "updated_at": "atualizacao"}
    df = df.rename(columns={c: n for c, n in nomes.items() if c in df.columns})
    faltando = [c for c in ("ativo", "data", "tipo") if c not in df.columns]
    if faltando:
        raise Falha(f"A query do INOA não trouxe: {', '.join(faltando)}. Confira tasks/eventos_sac/aws/query_inoa.py.")
    for col in ("data", "efetivacao"):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col].astype(str).str[:10], errors="coerce")
    df["atualizacao"] = pd.to_datetime(df.get("atualizacao"), errors="coerce") if "atualizacao" in df.columns else pd.NaT
    df["ativo"] = df["ativo"].astype(str).str.strip().str.upper()
    df["tipo"] = df["tipo"].astype(str).str.strip()
    df = df[df["data"].notna() & (df["ativo"] != "")]
    # mesma regra do ROW_NUMBER: fica a atualização mais recente de cada ativo + tipo + data
    df = (df.sort_values("atualizacao", ascending=False, na_position="last")
            .drop_duplicates(["ativo", "tipo", "data"]).reset_index(drop=True))
    return df


def ativos_seguros(ativos) -> tuple[list[str], list[str]]:
    """Separa os códigos que podem entrar na query (letras e números) dos inválidos."""
    ok, ruins = [], []
    for a in sorted(set(ativos)):
        (ok if _SEGURO.match(a) else ruins).append(a)
    return ok, ruins


def buscar_fluxo(base: str, ativos: list[str], ini: pd.Timestamp) -> pd.DataFrame:
    """Fluxo completo dos lastros com posição na base (D-7 a D-1) dos ativos do INOA."""
    if not ativos:
        return pd.DataFrame()
    if not _SEGURO.match(base):
        raise Falha(f"Base inválida: {base!r}")
    de, ate = janela_posicao(ini)
    um = pd.Timedelta(days=1)
    q = (QUERY_INOA_FLUXO.replace("{base}", base)
         .replace("{ativos}", ", ".join(f"'{a}'" for a in ativos))
         .replace("{posicao_de}", f"{de:%Y-%m-%d}")
         .replace("{posicao_ate_exclusivo}", f"{ate + um:%Y-%m-%d}"))
    return executar_query(q)
