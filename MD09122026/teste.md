# Eventos SAC + INOA: ajustes (código completo)

Todos os arquivos abaixo são **substituídos inteiros**: abra o arquivo no caminho indicado, apague tudo e
cole o código da seção. A raiz é a pasta do projeto (`C:\PyProjects\CENTRAL_RF`).

O que muda:

- **Tipos de instrumento** no `setup\Config\tipos_inoa.json` (`"tipos_instrumento"`); SWAP, CFF etc. ficam
  de fora antes de tudo e só aparecem como contagem no console.
- **Console enxuto**: tabela "INOA no período" e tabela "Tipos de evento sem tradução" (tipo e quantidade).
- **Janela "Incluídos pelo INOA"** (Base, Ativo, Lastro, Data), aberta pelo quadro.
- **Resgates**: a lista só abre quando clicar no quadro.

| # | Arquivo | Ação |
|---|---|---|
| 1 | `tasks\eventos_sac\aws\query_inoa.py` | substituir inteiro |
| 2 | `tasks\eventos_sac\inoa\parametros.py` | substituir inteiro |
| 3 | `tasks\eventos_sac\inoa\tipos.py` | substituir inteiro |
| 4 | `tasks\eventos_sac\inoa\consulta.py` | substituir inteiro |
| 5 | `tasks\eventos_sac\eventos_inoa.py` | substituir inteiro |
| 6 | `app\pages\eventos_sac.py` | substituir inteiro |

> O seu `tipos_inoa.json` não precisa ser editado: na primeira execução a Central acrescenta
> `"tipos_instrumento": ["CRI", "CRA", "DEB", "NC"]` e renomeia `"tipos"` para `"tipos_evento"`,
> mantendo o que você já tinha.

---

## 1. `tasks\eventos_sac\aws\query_inoa.py`

Query do INOA agora traz o "tipo instrumento". Se você mexeu na query, mantenha essa coluna no SELECT.

```python
"""
Queries do complemento INOA (Athena).

QUERY_INOA: eventos do INOA no período (a sua query, com o período no lugar do dia fixo).
    {data_de}  {data_ate}   aaaa-mm-dd, inclusive (filtra pela "data original")
    O PARTITION BY não tem a "taxa": assim fica só a última atualização de cada evento.
    "tipo instrumento" (CRI, CRA, DEB, SWAP...) filtra pelos tipos_instrumento do tipos_inoa.json.

QUERY_INOA_FLUXO: fluxo completo dos lastros, com posição na base, dos ativos que o INOA trouxe.
    É a query_eventos do SAC trocando "lastros com evento no intervalo" por
    "lastros cujo codigo_clearing está na lista do INOA".
    {base}  {ativos}  {posicao_de}  {posicao_ate_exclusivo}
"""

QUERY_INOA = """
WITH eventos_filtrados AS (
    SELECT *,
        ROW_NUMBER() OVER (
            PARTITION BY "código instrumento",
                         "tipo",
                         SUBSTR("data original", 1, 10)
            ORDER BY "updated_at" DESC
        ) AS rn
    FROM "db_corp_custodiademercadodecapitais_ativosfundosestruturados_sor_01"."eventos_de_instrumentos"
    WHERE SUBSTR("data original", 1, 10) BETWEEN '{data_de}' AND '{data_ate}'
)
SELECT "código instrumento",
       "tipo instrumento",
       "data original",
       "data de efetivação",
       "tipo",
       "updated_at" AS "última atualização"
FROM eventos_filtrados
WHERE rn = 1
ORDER BY "código instrumento", "data original"
"""

QUERY_INOA_FLUXO = """
WITH
lastros_com_posicao AS (
    SELECT
        posicao.codigo_ativo_lastro AS codigo_lastro,
        posicao.sigla_sistema_origem,
        MAX(CASE WHEN posicao.indicador_publico_privado = 'U' THEN 'S' ELSE 'N' END) AS titulo_publico
    FROM db_corp_custodiademercadodecapitais_hubdadosinvesmentservices_sor_01.tbih3_posicao_fundo_renda_fixa posicao
    WHERE posicao.sigla_sistema_origem = '{base}'
      AND posicao.data_posicao >= TIMESTAMP '{posicao_de} 00:00:00'
      AND posicao.data_posicao <  TIMESTAMP '{posicao_ate_exclusivo} 00:00:00'
    GROUP BY posicao.codigo_ativo_lastro, posicao.sigla_sistema_origem
),
lastros_inoa AS (
    SELECT DISTINCT
        cad.codigo_lastro,
        cad.sigla_sistema_origem,
        p.titulo_publico
    FROM db_corp_custodiademercadodecapitais_hubdadosinvesmentservices_sor_01.tbih3_cadastro_ativo_lastro_renda_fixa cad
    INNER JOIN lastros_com_posicao p
            ON p.codigo_lastro        = cad.codigo_lastro
           AND p.sigla_sistema_origem = cad.sigla_sistema_origem
    WHERE cad.sigla_sistema_origem = '{base}'
      AND TRIM(cad.codigo_clearing) IN ({ativos})
)
SELECT
    sel.codigo_lastro,
    ev.data_evento,
    ev.sigla_evento,
    ev.percentual_juros_evento,
    sel.sigla_sistema_origem,
    cad_lastro.tipo_ativo,
    cad_lastro.data_vencimento,
    cad_lastro.codigo_clearing,
    cad_lastro.indicador_compromissada,
    sel.titulo_publico,
    'INOA' AS origem_selecao
FROM lastros_inoa sel
LEFT JOIN db_corp_custodiademercadodecapitais_hubdadosinvesmentservices_sor_01.tbih3_cadastro_ativo_evento_renda_fixa ev
       ON ev.codigo_lastro        = sel.codigo_lastro
      AND ev.sigla_sistema_origem = sel.sigla_sistema_origem
LEFT JOIN db_corp_custodiademercadodecapitais_hubdadosinvesmentservices_sor_01.tbih3_cadastro_ativo_lastro_renda_fixa cad_lastro
       ON cad_lastro.codigo_lastro        = sel.codigo_lastro
      AND cad_lastro.sigla_sistema_origem = sel.sigla_sistema_origem
ORDER BY
    cad_lastro.codigo_clearing,
    sel.codigo_lastro,
    ev.data_evento,
    ev.sigla_evento
"""
```

---

## 2. `tasks\eventos_sac\inoa\parametros.py`

Lista padrão de tipos de instrumento (CRI, CRA, DEB, NC) e ExtraordinaryInterest = Juros.

```python
"""
Parâmetros do complemento INOA (Eventos SAC). Ajuste aqui sem mexer no resto.
"""

DSN_ATHENA = "AWS Athena ODBC"
DIAS_UTEIS_POSICAO = 7          # janela de posição: D-7 a D-1 úteis da data inicial (igual ao SAC)

# Tradução dos tipos do INOA (arquivo editável em setup\Config).
# Categorias aceitas:
#   JUROS, AMORTIZACAO, VENCIMENTO -> evento: se só o INOA trouxe, inclui J + I mínimos
#   RESGATE_ANTECIPADO             -> vai para a lista de Resgates antecipados (não inclui nada)
#   IGNORAR                        -> descarta o tipo sem aviso
NOME_TIPOS = "tipos_inoa.json"

# Tipos de instrumento do INOA que entram (coluna "tipo instrumento"). Os outros (SWAP, CFF...) são
# ignorados antes de tudo e só aparecem como contagem no console. A lista vale do tipos_inoa.json.
TIPOS_INSTRUMENTO_PADRAO = ["CRI", "CRA", "DEB", "NC"]

TIPOS_PADRAO = {
    "InterestPayment": "JUROS",
    "Amortization": "AMORTIZACAO",
    "ExtraordinaryAmortization": "AMORTIZACAO",
    "ExtraordinaryInterest": "JUROS",
    "Maturity": "VENCIMENTO",
    "TotalEarlyRedemption": "RESGATE_ANTECIPADO",
}
CATEGORIAS_EVENTO = {"JUROS", "AMORTIZACAO", "VENCIMENTO"}
CATEGORIA_RESGATE = "RESGATE_ANTECIPADO"
CATEGORIA_IGNORAR = "IGNORAR"
ROTULO = {"JUROS": "Juros", "AMORTIZACAO": "Amortização", "VENCIMENTO": "Vencimento",
          "RESGATE_ANTECIPADO": "Resgate antecipado"}

# Arquivos gerados
#   Upload: <Upload>\<BASE>\fluxo_INOA_<BASE>_<ini>_a_<fim>.txt (mesmo layout do upload do SAC)
#   Saída:  <Saida>\INOA\<BASE>\  (Excel ANTES/DEPOIS das inclusões + INOA_<BASE>_<ini>_a_<fim>.xlsx)
#   Resgates: <Eventos SAC>\Resgates\RESGATES_<ini>_a_<fim>.csv
PREFIXO_UPLOAD = "fluxo_INOA"
PASTA_SAIDA_INOA = "INOA"
NOME_RESGATES = "RESGATES_{sufixo}.csv"
```

---

## 3. `tasks\eventos_sac\inoa\tipos.py`

Lê/cria o tipos_inoa.json com "tipos_instrumento" e "tipos_evento"; converte o arquivo antigo sozinho.

```python
"""
Configuração do INOA: setup\\Config\\tipos_inoa.json (criado com o padrão na 1ª vez).

{
  "tipos_instrumento": ["CRI", "CRA", "DEB", "NC"],     <- só esses tipos de instrumento entram
  "tipos_evento": { "InterestPayment": "JUROS", ... }    <- tradução dos eventos
}

Arquivo antigo (só com "tipos") continua valendo: vira "tipos_evento", e a lista de instrumentos
é acrescentada no arquivo com o padrão, para você editar.
"""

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


def _padrao() -> dict:
    return {"tipos_instrumento": list(P.TIPOS_INSTRUMENTO_PADRAO), "tipos_evento": dict(P.TIPOS_PADRAO)}


def _gravar(caminho: Path, dados: dict) -> None:
    caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")


def garantir_tipos() -> Path:
    """Cria o arquivo, ou acrescenta as chaves que faltam (sem mexer no que você já configurou)."""
    caminho = arquivo_tipos()
    if not caminho.exists():
        _gravar(caminho, _padrao())
        return caminho
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except ValueError:
        return caminho                      # com erro: carregar_tipos() avisa
    if not isinstance(dados, dict):
        return caminho
    mudou = False
    if "tipos_evento" not in dados:
        dados["tipos_evento"] = dados.pop("tipos", None) or dict(P.TIPOS_PADRAO)
        mudou = True
    if "tipos_instrumento" not in dados:
        dados = {"tipos_instrumento": list(P.TIPOS_INSTRUMENTO_PADRAO), **dados}
        mudou = True
    if mudou:
        _gravar(caminho, dados)
    return caminho


def carregar_tipos() -> tuple[list[str], dict[str, str]]:
    """(tipos de instrumento aceitos, {"interestpayment": "JUROS", ...}).
    Na tradução, o padrão de parametros.py vale para o que não estiver no arquivo; o arquivo ganha."""
    caminho = garantir_tipos()
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        instrumentos = [str(t).strip().upper() for t in dados.get("tipos_instrumento", []) if str(t).strip()]
        eventos = dados.get("tipos_evento", dados.get("tipos", {}))
        mapa = {str(k).strip().lower(): str(v).strip().upper() for k, v in P.TIPOS_PADRAO.items()}
        mapa.update({str(k).strip().lower(): str(v).strip().upper() for k, v in eventos.items()})
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValueError(f"{caminho.name} com erro de formato ({exc}). Corrija ou apague para recriar.") from None
    if not instrumentos:
        raise ValueError(f"{caminho.name}: a lista \"tipos_instrumento\" está vazia.")
    return instrumentos, mapa
```

---

## 4. `tasks\eventos_sac\inoa\consulta.py`

Padroniza a coluna "tipo instrumento" e explica no erro qual coluna faltou.

```python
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
    nomes = {"codigo_instrumento": "ativo", "tipo_instrumento": "instrumento",
             "data_original": "data", "data_de_efetivacao": "efetivacao",
             "tipo": "tipo", "ultima_atualizacao": "atualizacao", "updated_at": "atualizacao"}
    df = df.rename(columns={c: n for c, n in nomes.items() if c in df.columns})
    faltando = [c for c in ("ativo", "instrumento", "data", "tipo") if c not in df.columns]
    if faltando:
        originais = {"ativo": "código instrumento", "instrumento": "tipo instrumento", "data": "data original", "tipo": "tipo"}
        raise Falha(f"A query do INOA não trouxe a(s) coluna(s): {', '.join(originais[c] for c in faltando)}. "
                    "Confira tasks/eventos_sac/aws/query_inoa.py.")
    for col in ("data", "efetivacao"):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col].astype(str).str[:10], errors="coerce")
    df["atualizacao"] = pd.to_datetime(df.get("atualizacao"), errors="coerce") if "atualizacao" in df.columns else pd.NaT
    df["ativo"] = df["ativo"].astype(str).str.strip().str.upper()
    df["tipo"] = df["tipo"].astype(str).str.strip()
    df["instrumento"] = df["instrumento"].fillna("").astype(str).str.strip().str.upper()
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
```

---

## 5. `tasks\eventos_sac\eventos_inoa.py`

Filtro por tipo de instrumento, tabelinhas no console e a lista dos incluídos para a janela.

```python
"""
Eventos SAC + complemento INOA: rotina do botão "Processar eventos".

1. Roda o Eventos SAC de sempre (tasks.eventos_sac.eventos_sac.executar), sem mudança.
2. Se "Complementar com INOA" estiver ligado:
   - busca os eventos do INOA no período (uma vez) e traduz os tipos (tipos_inoa.json);
   - TotalEarlyRedemption -> lista de Resgates antecipados; tipo sem tradução -> aviso;
   - por base: posição -> já no SAC? -> só no INOA ganha J mínimo e passa pelo
     processar_eventos do SAC -> upload INOA à parte.

params = {
    "inicio": "aaaa-mm-dd", "fim": "aaaa-mm-dd", "bases": [...],
    "saida": "...", "upload": "...", "filtros": "...filtros.json",   # os mesmos do Eventos SAC
    "inoa": True,          # interruptor "Complementar com INOA"
    "resultado": {},       # a rotina coloca aqui o resumo para os quadros da tela
}
"""

import json
from pathlib import Path

import pandas as pd

from app.worker import Falha
from .inoa import comparacao as C
from .inoa import parametros as P
from .inoa.arquivos import gravar_comparacao, gravar_resgates, gravar_upload, pasta_resgates
from .inoa.consulta import ativos_seguros, buscar_eventos_inoa, buscar_fluxo
from .inoa.tipos import carregar_tipos

CHAVES_TELA = {"inoa", "resultado"}     # o resto do params vai para o Eventos SAC como sempre


def _modulos_sac():
    """tratamento_fluxo e exportacao do Eventos SAC (o caminho depende de como o projeto importa)."""
    try:
        from tasks.eventos_sac.eventos import exportacao as exp
        from tasks.eventos_sac.eventos import tratamento_fluxo as tf
    except ImportError:
        from eventos import exportacao as exp            # projeto_eventos original
        from eventos import tratamento_fluxo as tf
    return tf, exp


class _CtxFaixa:
    """Repassa tudo para o contexto da tela, mas encaixa o progresso numa faixa (ex.: 0 a 70%)."""

    def __init__(self, ctx, de: int, ate: int):
        self._ctx, self._de, self._ate = ctx, de, ate

    def progress(self, valor):
        self._ctx.progress(int(self._de + (self._ate - self._de) * max(0, min(100, valor)) / 100))

    def __getattr__(self, nome):
        return getattr(self._ctx, nome)


def _tipos_ativo(arquivo) -> list[str] | None:
    try:
        dados = json.loads(Path(arquivo).read_text(encoding="utf-8"))
        tipos = [str(t).strip() for t in dados.get("tipos_ativo", []) if str(t).strip()]
        return tipos or None
    except (OSError, ValueError, TypeError):
        return None


def executar(params: dict, ctx) -> str:
    holder = params.get("resultado")
    if holder is None:
        holder = {}
    holder.clear()
    usar_inoa = bool(params.get("inoa"))

    # 1) SAC -------------------------------------------------------------------------
    from tasks.eventos_sac.eventos_sac import executar as executar_sac

    params_sac = {k: v for k, v in params.items() if k not in CHAVES_TELA}
    falha_sac, msg_sac = None, ""
    try:
        msg_sac = executar_sac(params_sac, _CtxFaixa(ctx, 0, 70 if usar_inoa else 100)) or ""
    except Falha as exc:
        falha_sac = exc
        ctx.log("O SAC terminou com falha; o INOA roda mesmo assim.", "warn")
    ctx.check()
    if not usar_inoa:
        if falha_sac:
            raise falha_sac
        return msg_sac

    # 2) INOA ------------------------------------------------------------------------
    tf, exp = _modulos_sac()
    ini, fim = pd.Timestamp(params["inicio"]).normalize(), pd.Timestamp(params["fim"]).normalize()
    bases = list(params["bases"])
    pasta_saida, pasta_upload = Path(params["saida"]), Path(params["upload"])
    tipos_ativo = _tipos_ativo(params.get("filtros", ""))

    ctx.section("INOA")
    try:
        instrumentos, mapa = carregar_tipos()
    except ValueError as exc:
        raise Falha(str(exc)) from None
    ctx.log(f"Consultando o INOA de {ini:%d/%m/%Y} a {fim:%d/%m/%Y}...", "step")
    bruto = buscar_eventos_inoa(ini, fim)
    ctx.check()

    # 1) tipo de instrumento (tipos_inoa.json): o resto (SWAP, CFF...) é ignorado e só conta
    aceito = bruto["instrumento"].isin(instrumentos)
    ignorados = (bruto[~aceito].drop_duplicates("ativo")["instrumento"].replace("", "(vazio)")
                 .value_counts().sort_values(ascending=False))
    inoa = bruto[aceito].copy()

    # 2) tradução do tipo do evento
    inoa["categoria"] = inoa["tipo"].str.lower().map(mapa)
    nao_mapeados = inoa[inoa["categoria"].isna()]
    eventos = inoa[inoa["categoria"].isin(P.CATEGORIAS_EVENTO)]
    resgates = inoa[inoa["categoria"] == P.CATEGORIA_RESGATE]
    ativos_ok, ruins = ativos_seguros(set(eventos["ativo"]) | set(resgates["ativo"]))

    ctx.table("INOA no período", [
        ("Linhas · ativos no período", f"{len(bruto)} · {bruto['ativo'].nunique()}"),
        (f"Considerados ({', '.join(instrumentos)})", f"{inoa['ativo'].nunique()} ativo(s)"),
        ("Ignorados pelo tipo de instrumento",
         " · ".join(f"{t} {n}" for t, n in ignorados.items()) if len(ignorados) else "nenhum"),
        ("Resgates antecipados (antes da posição)", resgates["ativo"].nunique()),
    ])
    sem_traducao = (nao_mapeados.drop_duplicates(["ativo", "tipo"]).groupby("tipo")["ativo"].nunique()
                    .sort_values(ascending=False))
    if len(sem_traducao):
        ctx.table(f"Tipos de evento sem tradução ({P.NOME_TIPOS})",
                  [(t, f"{n} ativo{'s' if n > 1 else ''}") for t, n in sem_traducao.items()])
    if ruins:
        ctx.log(f"{len(ruins)} código(s) fora do padrão, não consultado(s): {', '.join(ruins[:5])}"
                + (" ..." if len(ruins) > 5 else ""), "warn")
    avisos = [f"Tipo \"{t}\" sem tradução ({n} ativo{'s' if n > 1 else ''})" for t, n in sem_traducao.items()]
    avisos += [f"{a}: código fora do padrão, não consultado" for a in ruins]
    eventos = eventos[eventos["ativo"].isin(ativos_ok)]
    resgates = resgates[resgates["ativo"].isin(ativos_ok)]
    ctx.progress(74)

    resumo_bases, todos_resgates, arquivos, incluidos = {}, [], [], []
    for i, base in enumerate(bases):
        ctx.check()
        ctx.section(f"{base} · INOA")
        fluxo = buscar_fluxo(base, ativos_ok, ini)
        res = C.comparar(base, eventos, fluxo, ini, fim, tf.PERCENTUAL_MINIMO)
        todos_resgates += C.resgates_da_base(base, resgates, fluxo)

        upload = None
        if not res.df_inclusao.empty:
            pasta = pasta_saida / P.PASTA_SAIDA_INOA / base
            info = {"Origem": "Complemento INOA", "Base": base,
                    "Fluxo - data inicial": f"{ini:%d/%m/%Y}", "Fluxo - data final": f"{fim:%d/%m/%Y}"}
            antes, depois, resultado_tf = exp.gerar_excels(
                res.df_inclusao, ini, fim, pasta, levar_para_dia_util=True,
                tipos_ativo=tipos_ativo, info_execucao=info)
            C.classificar(res, resultado_tf, tf.COL_LASTRO)
            upload = gravar_upload(resultado_tf.fluxo_tratado, base, pasta_upload, ini, fim, exp)
            arquivos += [p for p in (upload, Path(depois)) if p]
        else:
            gravar_upload(None, base, pasta_upload, ini, fim, exp)   # apaga upload INOA velho
        comp = gravar_comparacao(res, pasta_saida / P.PASTA_SAIDA_INOA / base, ini, fim)
        arquivos.append(comp)

        incluidos += [{"base": base, "ativo": c["ativo"], "lastro": c["lastro"], "data": c["data"]}
                      for c in res.comparacao if c["situacao"] == "INCLUIDO"]
        n_inc = len({c["lastro"] for c in res.comparacao if c["situacao"] == "INCLUIDO"})
        n_sac = len({c["lastro"] for c in res.comparacao if c["situacao"] == "SAC"})
        n_fora = len({c["lastro"] for c in res.comparacao if c["situacao"] not in ("INCLUIDO", "SAC")})
        resumo_bases[base] = {"incluidos": n_inc, "sac": n_sac, "fora": n_fora, "sem_posicao": res.sem_posicao}
        ctx.table(f"INOA · {base}", [
            ("Já no SAC (lastros)", n_sac),
            ("Incluídos: J + I mínimos (lastros)", n_inc),
            ("Fora do upload (vencendo, divergência, pendência...)", n_fora),
            (f"Ativos sem posição no {base}", res.sem_posicao),
        ])
        for c in res.comparacao:
            if c["situacao"] not in ("INCLUIDO", "SAC"):
                ctx.log(f"{c['ativo']} / {c['lastro']}: {C.SITUACOES[c['situacao']][0]} · {c['obs']}", "warn")
        for a in res.avisos:
            ctx.log(a, "warn")
        avisos += res.avisos
        ctx.progress(74 + int(22 * (i + 1) / max(1, len(bases))))

    # Resgates antecipados + avisos gerais ---------------------------------------------
    ctx.section("INOA · resultado")
    lista_resgates = C.juntar_resgates(todos_resgates)
    arq_resgates = gravar_resgates(lista_resgates, pasta_resgates(pasta_saida), ini, fim)
    arquivos.append(arq_resgates)
    if lista_resgates:
        ctx.log(f"{len(lista_resgates)} resgate(s) antecipado(s) com posição: "
                + ", ".join(r["ativo"] for r in lista_resgates[:6])
                + (" ..." if len(lista_resgates) > 6 else ""), "warn")
    ctx.files(arquivos, "Arquivos do INOA")
    ctx.progress(100)

    total_inc = sum(r["incluidos"] for r in resumo_bases.values())
    holder.update({
        "inoa": True,
        "ativos": int(inoa["ativo"].nunique()),
        "linhas": int(len(bruto)),
        "instrumentos": instrumentos,
        "incluidos_lista": incluidos,
        "ja_sac": sum(r["sac"] for r in resumo_bases.values()),
        "incluidos": {b: r["incluidos"] for b, r in resumo_bases.items()},
        "resgates": lista_resgates,
        "arquivo_resgates": str(arq_resgates),
        "avisos": avisos,
    })

    msg_inoa = f"INOA: {total_inc} lastro(s) incluído(s), {len(lista_resgates)} resgate(s) antecipado(s)."
    if falha_sac:
        raise Falha(f"{falha_sac} {msg_inoa}")
    return f"{msg_sac.rstrip('.')}. {msg_inoa}" if msg_sac else msg_inoa
```

---

## 6. `app\pages\eventos_sac.py`

Janela dos Incluídos pelo INOA, "Ver ›" nos quadros clicáveis e lista de resgates fechada até o clique.

```python
"""
Tela Eventos SAC, com o complemento INOA.

Em cima: quadros (Eventos INOA, Já no SAC, Incluídos pelo INOA, Resgates antecipados).
Clicar no quadro de resgates abre/fecha a lista (até 2 ativos; "Abrir lista" mostra todos numa janela).
Embaixo: o console da execução.

A lógica fica em tasks/eventos_sac: o SAC de sempre (eventos_sac.py) e o INOA (eventos_inoa.py + inoa/).
"""

from datetime import date, timedelta
from pathlib import Path

import config
from core import configuracoes as cfg

from .. import icons, theme
from ..qt import QtCore, QtWidgets, Qt, Signal
from ..widgets import (ChipGroup, Field, GhostButton, IconButton, LogConsole, Panel, PrimaryButton,
                       SwitchRow, hline, label, open_path)
from .base import BasePage
from .premio import AL_C, Caixa, Filtros, StatTile, estilo_tabela, item, larguras, nova_tabela

W = QtWidgets
MAX_RESGATES_QUADRO = 2       # quantos ativos aparecem no quadro (o resto, em "Abrir lista")
CHAVE_INOA = "eventos_sac/complementar_inoa"

icons._PATHS.setdefault("calendario-ev", '<rect x="3" y="5" width="18" height="16" rx="2"/>'
                                          '<path d="M3 10h18M8 3v4M16 3v4"/>')


def _bases() -> list[str]:
    return list(getattr(config, "BASES_EVENTOS_SAC", None) or ["LZ", "XZ", "BN7"])


def _pasta(chave: str, padrao: str) -> Path:
    try:
        return cfg.pasta(chave)
    except KeyError:
        return cfg.pasta_raiz() / padrao


def _arquivo_filtros() -> Path:
    f = getattr(cfg, "arquivo_filtros_eventos", None)
    if callable(f):
        return Path(f())
    return _pasta("config", "Config") / getattr(config, "NOME_FILTROS_EVENTOS", "filtros.json")


def _inicio_padrao(hoje: date) -> date:
    """Dia seguinte ao último dia útil: na segunda já pega sábado e domingo (e feriados)."""
    try:
        from bizdays import Calendar

        anterior = Calendar.load(name="ANBIMA").preceding((hoje - timedelta(days=1)).isoformat())
        return anterior + timedelta(days=1)
    except Exception:  # noqa: BLE001 - sem bizdays: só o dia de hoje
        return hoje


def _data(campo: W.QDateEdit) -> date:
    q = campo.date()
    return date(q.year(), q.month(), q.day())


def _qdate(d: date) -> QtCore.QDate:
    return QtCore.QDate(d.year, d.month, d.day)


# ---------------------------------------------------------------------------
# Peças
# ---------------------------------------------------------------------------
class TileClicavel(StatTile):
    clicked = Signal()

    def __init__(self, titulo: str, tom: str):
        self._ativo = False          # antes do super(): o StatTile já chama restyle()
        self.ver = None
        super().__init__(titulo, tom)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ver = W.QLabel("Ver ›")
        topo = self.layout().itemAt(0).layout()
        if topo is not None:
            topo.addWidget(self.ver)
        self.restyle()

    def mousePressEvent(self, event):  # noqa: N802 - API Qt
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def set_ativo(self, ativo: bool):
        self._ativo = ativo
        self.restyle()

    def restyle(self):
        super().restyle()
        t = theme.current()
        cor = {"warn": t["warn"], "ok": t["success"], "error": t["danger"]}.get(getattr(self, "_tom", ""), t["accent"])
        self.setStyleSheet(f"QFrame#Panel {{ border: 1px solid {cor}; }}" if getattr(self, "_ativo", False) else "")
        if getattr(self, "ver", None) is not None:
            self.ver.setStyleSheet(f"color:{t['accent_text']}; font-size:12px; font-weight:600; background:transparent;")


class LinhaPasta(W.QFrame):
    """Caminho fixo, clicável (abre a pasta)."""

    def __init__(self, texto: str, caminho_fn):
        super().__init__()
        self.setObjectName("EvPasta")
        self._fn = caminho_fn
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = W.QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)
        self.ic = W.QLabel()
        self.tx = W.QLabel(texto)
        lay.addWidget(self.ic)
        lay.addWidget(self.tx, 1)
        self.restyle()

    def mousePressEvent(self, event):  # noqa: N802
        p = Path(self._fn())
        p.mkdir(parents=True, exist_ok=True)
        open_path(p)

    def restyle(self):
        t = theme.current()
        self.setStyleSheet(f"#EvPasta {{ background:{t['field']}; border:1px solid {t['border']}; border-radius:8px; }}"
                           f"#EvPasta:hover {{ border-color:{t['border_strong']}; }}"
                           f"QLabel {{ color:{t['ink']}; font-size:12px; background:transparent; border:none; }}")
        self.ic.setPixmap(icons.pixmap("folder", t["ink_muted"], 15))
        self.setToolTip(str(self._fn()))


def _estilo_data(t) -> str:
    return f"""
        QDateEdit {{ background: {t['field']}; border: 1px solid {t['border']}; border-radius: 8px;
                     padding: 6px 10px; color: {t['ink']}; font-size: 12px; min-height: 22px; }}
        QDateEdit:hover {{ border-color: {t['border_strong']}; }}
        QDateEdit::drop-down {{ border: none; width: 24px; }}
        QDateEdit::down-arrow {{ image: url("{theme._svg_asset('chevron-down', t['ink_muted'])}"); width: 12px; height: 12px; }}
    """


class ListaDialog(W.QDialog):
    """Janela central com uma lista (Resgates antecipados, Incluídos pelo INOA), filtro por base e rodapé."""

    def __init__(self, parent, titulo: str, tom: str, texto: str, colunas: list[str], larg: list[int],
                 esticar: int, linhas: list[list], bases_por_linha: list[list[str]], rodape: str,
                 botao: tuple[str, str, object] | None = None, negrito: int = 0, centro: tuple = ()):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(True)
        self._bases_por_linha = bases_por_linha
        t = theme.current()
        cor = {"warn": (t["warn"], t["warn_soft"]), "accent": (t["accent"], t["accent_soft"])}.get(tom, (t["accent"], t["accent_soft"]))

        fora = W.QVBoxLayout(self)
        fora.setContentsMargins(0, 0, 0, 0)
        card = W.QFrame()
        card.setObjectName("EvModal")
        card.setStyleSheet(f"#EvModal {{ background:{t['surface']}; border:1px solid {t['border']}; border-radius:14px; }}")
        fora.addWidget(card)
        lay = W.QVBoxLayout(card)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(12)

        topo = W.QHBoxLayout()
        dot = W.QLabel()
        dot.setFixedSize(8, 8)
        dot.setStyleSheet(f"background:{cor[0]}; border-radius:4px;")
        cnt = W.QLabel(str(len(linhas)))
        cnt.setStyleSheet(f"background:{cor[1]}; color:{cor[0]}; border-radius:9px; padding:1px 8px; font-weight:700;")
        fechar_x = W.QPushButton("✕")
        fechar_x.setFlat(True)
        fechar_x.setCursor(Qt.CursorShape.PointingHandCursor)
        fechar_x.setStyleSheet(f"color:{t['ink_muted']}; border:none; font-size:14px; padding:2px 6px;")
        fechar_x.clicked.connect(self.reject)
        for w_ in (dot, label(titulo, "PanelTitle"), cnt):
            topo.addWidget(w_)
        topo.addStretch(1)
        topo.addWidget(fechar_x)
        lay.addLayout(topo)
        lay.addWidget(label(texto, "Hint", wrap=True))

        todas = sorted({b for bs in bases_por_linha for b in bs},
                       key=lambda b: _bases().index(b) if b in _bases() else 9)
        self.filtros = Filtros([["Todos"] + todas], [True])
        self.filtros.contar(0, {"Todos": len(linhas), **{b: sum(1 for bs in bases_por_linha if b in bs) for b in todas}})
        self.filtros.changed.connect(self._filtrar)
        lay.addWidget(self.filtros)

        self.tb = nova_tabela(colunas)
        estilo_tabela(self.tb)
        larguras(self.tb, larg, esticar)
        self.tb.setRowCount(len(linhas))
        for r, valores in enumerate(linhas):
            for c, v in enumerate(valores):
                self.tb.setItem(r, c, item(v, AL_C if c in centro else None, negrito=(c == negrito)))
        self.tb.setMinimumHeight(min(10, max(3, len(linhas))) * 31 + 34)
        lay.addWidget(self.tb, 1)

        rod = W.QHBoxLayout()
        rod.addWidget(label(rodape, "Hint"), 1)
        if botao:
            texto_bt, icone, acao = botao
            bt = GhostButton(texto_bt, icone)
            bt.clicked.connect(acao)
            rod.addWidget(bt)
        bt_ok = W.QPushButton("Fechar")
        bt_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        bt_ok.setStyleSheet(f"background:{t['accent']}; color:#fff; border:none; border-radius:8px;"
                            f"padding:8px 18px; font-weight:600;")
        bt_ok.clicked.connect(self.accept)
        rod.addWidget(bt_ok)
        lay.addLayout(rod)
        self.resize(sum(x or 200 for x in larg) + 80, min(620, 260 + 31 * len(linhas)))

    def _filtrar(self):
        base = self.filtros.escolha(0)
        for r, bs in enumerate(self._bases_por_linha):
            self.tb.setRowHidden(r, base not in (None, "Todos") and base not in bs)

    def exec_central(self):
        janela = self.parent().window()
        veu = W.QWidget(janela)
        veu.setStyleSheet("background: rgba(6, 12, 36, 110);")
        veu.setGeometry(janela.rect())
        veu.show()
        geo = janela.frameGeometry()
        self.move(geo.center() - QtCore.QPoint(self.width() // 2, self.height() // 2))
        try:
            return self.exec()
        finally:
            veu.deleteLater()


def _quando(v) -> str:
    return "" if v is None or str(v) == "NaT" else v.strftime("%d/%m %H:%M")


# ---------------------------------------------------------------------------
# Tela
# ---------------------------------------------------------------------------
class EventosSACPage(BasePage):
    title = "Eventos SAC"
    description = "Antecipação dos eventos do SAC, com complemento do INOA para o que o SAC não trouxe."
    nav_icon = "calendario-ev"
    nav_label = "Eventos SAC"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._holder: dict = {}
        self._resgates: list = []
        self._incluidos: list = []
        self._arquivo_resgates = ""
        self._periodo = ""
        self._tarefa = ""
        self._settings = QtCore.QSettings("CentralRF", "CentralEventos")

        root = W.QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(16)
        root.addWidget(self._painel_parametros())
        root.addLayout(self._painel_resultado(), 1)
        self._limpar_quadros()
        self._restyle()

    # ------------------------------------------------------------ parâmetros
    def _painel_parametros(self) -> W.QWidget:
        p = Panel("Parâmetros", spacing=12)
        p.setFixedWidth(360)

        hoje = date.today()
        datas = W.QWidget()
        dl = W.QHBoxLayout(datas)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(8)
        self.dt_ini, self.dt_fim = W.QDateEdit(), W.QDateEdit()
        for d, valor in ((self.dt_ini, _inicio_padrao(hoje)), (self.dt_fim, hoje)):
            d.setCalendarPopup(True)
            d.setDisplayFormat("dd/MM/yyyy")
            d.setDate(_qdate(valor))
            minimo = getattr(config, "DATA_MINIMA_EVENTOS", None)
            try:
                if minimo:
                    md = minimo if isinstance(minimo, date) else date.fromisoformat(str(minimo)[:10])
                    d.setMinimumDate(_qdate(md))
            except ValueError:
                pass
        self.lb_ate = label("até", "Hint")
        dl.addWidget(self.dt_ini, 1)
        dl.addWidget(self.lb_ate)
        dl.addWidget(self.dt_fim, 1)
        self.f_datas = Field("Período", datas, "Segunda-feira: inclua o fim de semana e os feriados no período.")
        p.body.addWidget(self.f_datas)

        self.bases = ChipGroup(_bases())
        for c in self.bases._chips:
            c.setChecked(True)
        if getattr(self.bases, "_all", None):
            self.bases._all.setChecked(True)
        self.f_bases = Field("Bases", self.bases)
        self.bases.changed.connect(lambda _: self.f_bases.set_hint(""))
        p.body.addWidget(self.f_bases)

        pastas = W.QWidget()
        pl = W.QVBoxLayout(pastas)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(6)
        self.pasta_saida = LinhaPasta("Eventos SAC\\Saida", lambda: _pasta("eventos_saida", "Eventos SAC/Saida"))
        self.pasta_upload = LinhaPasta("Eventos SAC\\Upload", lambda: _pasta("eventos_upload", "Eventos SAC/Upload"))
        pl.addWidget(self.pasta_saida)
        pl.addWidget(self.pasta_upload)
        p.body.addWidget(Field("Arquivos gerados", pastas))

        p.body.addWidget(hline())
        self.sw_inoa = SwitchRow("Complementar com INOA",
                                 "Evento que só o INOA trouxe ganha J + I mínimos e sai num upload à parte (fluxo_INOA).")
        self.sw_inoa.setChecked(self._settings.value(CHAVE_INOA, True, type=bool))
        sinal = getattr(self.sw_inoa, "toggled", None)
        if sinal is not None:
            sinal.connect(lambda v: self._settings.setValue(CHAVE_INOA, bool(v)))
        p.body.addWidget(self.sw_inoa)

        self.cx_ordem = Caixa(lambda t: (
            f'<span style="color:{t["accent_text"]}; font-weight:600;">Ordem:</span> '
            f'<span style="color:{t["ink"]};">1. o ativo tem posição na base? &nbsp;2. o SAC já trouxe o lastro no '
            f'período? &nbsp;3. se não, inclui pelo INOA.</span><br>'
            f'<span style="color:{t["ink_muted"]};">TotalEarlyRedemption vai para a lista de </span>'
            f'<span style="color:{t["accent_text"]}; font-weight:600;">Resgates antecipados</span>.'), "accent")
        p.body.addWidget(self.cx_ordem)

        tipos = W.QHBoxLayout()
        tipos.addWidget(label("Tradução dos tipos", "Hint"))
        tipos.addStretch(1)
        self.bt_tipos = W.QPushButton("Config\\tipos_inoa.json")
        self.bt_tipos.setFlat(True)
        self.bt_tipos.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bt_tipos.clicked.connect(self._abrir_tipos)
        tipos.addWidget(self.bt_tipos)
        p.body.addLayout(tipos)

        p.body.addStretch(1)
        self._run_button = PrimaryButton("Processar eventos", "play")
        self._run_button.setToolTip("Ctrl+Enter")
        self._run_button.clicked.connect(self.run)
        p.body.addWidget(self._run_button)
        return p

    # ------------------------------------------------------------- resultado
    def _painel_resultado(self) -> W.QLayout:
        col = W.QVBoxLayout()
        col.setSpacing(12)

        tiles = W.QHBoxLayout()
        tiles.setSpacing(12)
        self.t_inoa = StatTile("Eventos INOA", "accent")
        self.t_sac = StatTile("Já no SAC", "ok")
        self.t_inc = TileClicavel("Incluídos pelo INOA", "accent")
        self.t_inc.clicked.connect(self._abrir_incluidos)
        self.t_resg = TileClicavel("Resgates", "warn")
        self.t_resg.clicked.connect(self._alternar_resgates)
        for t_ in (self.t_inoa, self.t_sac, self.t_inc, self.t_resg):
            tiles.addWidget(t_, 1)
        col.addLayout(tiles)

        # Quadro de resgates (abre/fecha pelo quadro de cima)
        self.box = Panel(None, margins=16, spacing=8)
        cab = W.QHBoxLayout()
        cab.setSpacing(8)
        self.box_dot = W.QLabel()
        self.box_dot.setFixedSize(8, 8)
        self.box_tit = label("Resgates antecipados", "PanelTitle")
        self.box_cnt = W.QLabel("0")
        self.box_hint = label("fora do upload · guardados em Eventos SAC\\Resgates", "Hint")
        self.bt_lista = GhostButton("Abrir lista", "external")
        self.bt_lista.clicked.connect(self._abrir_lista)
        self.bt_recolher = IconButton("chevron-down", "Recolher", obj="FieldButton", size=14)
        self.bt_recolher.clicked.connect(lambda: self._mostrar_box(False))
        for w_ in (self.box_dot, self.box_tit, self.box_cnt, self.box_hint):
            cab.addWidget(w_)
        cab.addStretch(1)
        cab.addWidget(self.bt_lista)
        cab.addWidget(self.bt_recolher)
        self.box.body.addLayout(cab)
        self.tb_resg = nova_tabela(["Ativo", "Data", "Bases", "Lastros", "Atualizado"])
        larguras(self.tb_resg, [130, 100, 100, 0, 120], 3)
        self.tb_resg.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.box.body.addWidget(self.tb_resg)
        self.lb_mais = W.QLabel()
        self.lb_mais.setTextFormat(Qt.TextFormat.RichText)
        self.lb_mais.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lb_mais.linkActivated.connect(lambda _: self._abrir_lista())
        self.box.body.addWidget(self.lb_mais)
        self.lb_vazio = label("Nenhum resgate antecipado no período.", "Hint")
        self.box.body.addWidget(self.lb_vazio)
        self.box.setVisible(False)
        col.addWidget(self.box)

        self.console = LogConsole()
        self.console.cancel_requested.connect(self.cancel)
        col.addWidget(self.console, 1)
        return col

    # ----------------------------------------------------------------- estilo
    def refresh_icons(self):
        super().refresh_icons()
        self._restyle()

    def _restyle(self):
        t = theme.current()
        for d in (self.dt_ini, self.dt_fim):
            d.setStyleSheet(_estilo_data(t))
        for w_ in (self.t_inoa, self.t_sac, self.t_inc, self.t_resg, self.cx_ordem, self.pasta_saida, self.pasta_upload):
            w_.restyle()
        self.bt_tipos.setStyleSheet(f"color:{t['info'] if 'info' in t else t['accent_text']}; border:none;"
                                    f"text-decoration: underline; font-size:12px; padding:0;")
        self.box_dot.setStyleSheet(f"background:{t['warn']}; border-radius:4px;")
        self.box_cnt.setStyleSheet(f"background:{t['warn_soft']}; color:{t['warn']}; border-radius:9px;"
                                   f"padding:1px 8px; font-weight:700;")
        estilo_tabela(self.tb_resg)
        self._preencher_box()

    # ----------------------------------------------------------------- quadros
    def _limpar_quadros(self, texto: str = ""):
        self.t_inoa.set("—", texto)
        self.t_sac.set("—", texto)
        self.t_inc.set("—", texto)
        self.t_resg.set("—", texto)

    def _atualizar_quadros(self, r: dict):
        inc = r.get("incluidos", {})
        self.t_inoa.set(r.get("ativos", 0), "ativos " + "/".join(r.get("instrumentos", [])))
        self.t_sac.set(r.get("ja_sac", 0), "lastros · o SAC vale")
        self.t_inc.set(sum(inc.values()), " · ".join(f"{b} {n}" for b, n in inc.items()) or "nenhum")
        self.t_resg.set(len(r.get("resgates", [])), "fora do upload")

    def _alternar_resgates(self):
        self._mostrar_box(not self.box.isVisible())

    def _mostrar_box(self, mostrar: bool):
        self.box.setVisible(mostrar)
        self.t_resg.set_ativo(mostrar)

    def _preencher_box(self):
        t = theme.current()
        res = self._resgates
        self.box_cnt.setText(str(len(res)))
        visiveis = res[:MAX_RESGATES_QUADRO]
        self.tb_resg.setRowCount(len(visiveis))
        for r, x in enumerate(visiveis):
            linha = [item(x["ativo"], negrito=True), item(x["data"].strftime("%d/%m/%Y"), AL_C),
                     item(", ".join(x["bases"]), AL_C), item(", ".join(x["lastros"])),
                     item(_quando(x["atualizacao"]), AL_C)]
            for c, it in enumerate(linha):
                self.tb_resg.setItem(r, c, it)
        self.tb_resg.setFixedHeight(34 + 31 * len(visiveis))
        self.tb_resg.setVisible(bool(visiveis))
        resto = len(res) - len(visiveis)
        self.lb_mais.setVisible(resto > 0)
        self.lb_mais.setText(f'<span style="color:{t["ink_muted"]};">+ {resto} ativo{"s" if resto > 1 else ""} · </span>'
                             f'<a href="#" style="color:{t["accent_text"]}; font-weight:600; text-decoration:none;">'
                             f'ver todos em Abrir lista</a>')
        self.lb_vazio.setVisible(not res)
        self.bt_lista.setEnabled(bool(res))

    def _abrir_lista(self):
        if not self._resgates:
            self.toast("Nenhum resgate antecipado no período.", "info")
            return
        res = self._resgates
        ListaDialog(
            self, "Resgates antecipados", "warn",
            f"TotalEarlyRedemption do INOA em ativos com posição, {self._periodo}. Não entram no upload; "
            "ficam guardados para a tela de Resgate antecipado.",
            ["Ativo", "Data", "Bases", "Lastros", "Atualizado"], [130, 100, 100, 0, 120], 3,
            [[x["ativo"], x["data"].strftime("%d/%m/%Y"), ", ".join(x["bases"]), ", ".join(x["lastros"]),
              _quando(x["atualizacao"])] for x in res],
            [x["bases"] for x in res], str(self._arquivo_resgates),
            ("Abrir CSV", "external", lambda: open_path(Path(self._arquivo_resgates))),
            centro=(1, 2, 4),
        ).exec_central()

    def _abrir_incluidos(self):
        inc = self._incluidos
        if not inc:
            self.toast("Nenhum lastro incluído pelo INOA nesta execução.", "info")
            return
        upload = _pasta("eventos_upload", "Eventos SAC/Upload")
        ListaDialog(
            self, "Incluídos pelo INOA", "accent",
            "Lastros que só o INOA trouxe e ganharam J + I mínimos. Vão para o fluxo_INOA_<BASE>.txt.",
            ["Base", "Ativo", "Lastro", "Data"], [70, 150, 0, 120], 2,
            [[x["base"], x["ativo"], x["lastro"], x["data"].strftime("%d/%m/%Y")] for x in inc],
            [[x["base"]] for x in inc], "Eventos SAC\\Upload\\<BASE>",
            ("Abrir pasta", "folder", lambda: open_path(upload)),
            negrito=1, centro=(0, 3),
        ).exec_central()

    def _abrir_tipos(self):
        from tasks.eventos_sac.inoa.tipos import garantir_tipos

        open_path(garantir_tipos())

    # ---------------------------------------------------------------- execução
    def run(self):
        if self.is_busy() or not self.ensure_ready():
            return
        bases = self.bases.selected()
        if not bases:
            self.f_bases.set_hint("Marque pelo menos uma base.", "error")
            self.toast("Marque pelo menos uma base.", "error")
            return
        ini, fim = _data(self.dt_ini), _data(self.dt_fim)
        if ini > fim:
            self.f_datas.set_hint("A data inicial é maior que a data final.", "error")
            self.toast("A data inicial é maior que a data final.", "error")
            return
        self.f_datas.set_hint("Segunda-feira: inclua o fim de semana e os feriados no período.")

        from tasks.eventos_sac.eventos_inoa import executar  # import aqui: a Central abre mais rápido

        usar_inoa = self.sw_inoa.isChecked()
        self._settings.setValue(CHAVE_INOA, usar_inoa)
        self._holder = {}
        self._periodo = f"de {ini:%d/%m/%Y} a {fim:%d/%m/%Y}"
        params = {
            "inicio": ini.isoformat(), "fim": fim.isoformat(), "bases": bases,
            "saida": str(_pasta("eventos_saida", "Eventos SAC/Saida")),
            "upload": str(_pasta("eventos_upload", "Eventos SAC/Upload")),
            "filtros": str(_arquivo_filtros()),
            "inoa": usar_inoa, "resultado": self._holder,
        }
        self._limpar_quadros("" if usar_inoa else "INOA desligado")
        self._resgates, self._incluidos = [], []
        self._preencher_box()
        self._mostrar_box(False)
        self._tarefa = "eventos"
        self.start_task(executar, params, f"Eventos SAC: {', '.join(bases)}" + (" + INOA" if usar_inoa else ""))

    def _on_done(self, status: str, message: str):
        super()._on_done(status, message)
        if self._tarefa != "eventos":
            return
        self._tarefa = ""
        r = self._holder
        if not r.get("inoa"):
            return
        self._atualizar_quadros(r)
        self._resgates = r.get("resgates", [])
        self._arquivo_resgates = r.get("arquivo_resgates", "")
        self._incluidos = r.get("incluidos_lista", [])
        self._preencher_box()
        self._mostrar_box(False)          # a lista de resgates só abre quando clicar no quadro
```

---

## Teste

1. Rode um dia com **Complementar com INOA** ligado.
2. No console, confira as tabelas **INOA no período** (considerados e ignorados por tipo de instrumento) e
   **Tipos de evento sem tradução**.
3. Abra o `setup\Config\tipos_inoa.json`: deve ter `"tipos_instrumento"` e `"tipos_evento"`.
4. Clique em **Incluídos pelo INOA → Ver ›**: abre a janela com Base, Ativo, Lastro e Data.
5. A lista de **Resgates** deve estar fechada no fim; clique no quadro para abrir.
