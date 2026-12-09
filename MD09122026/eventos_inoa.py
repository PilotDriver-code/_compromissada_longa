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
from .inoa import saida as S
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
        mapa = carregar_tipos()
    except ValueError as exc:
        raise Falha(str(exc)) from None
    ctx.log(f"Consultando o INOA de {ini:%d/%m/%Y} a {fim:%d/%m/%Y}...", "step")
    inoa = buscar_eventos_inoa(ini, fim)
    ctx.check()
    inoa["categoria"] = inoa["tipo"].str.lower().map(mapa)
    nao_mapeados = inoa[inoa["categoria"].isna()]
    eventos = inoa[inoa["categoria"].isin(P.CATEGORIAS_EVENTO)]
    resgates = inoa[inoa["categoria"] == P.CATEGORIA_RESGATE]
    ctx.log(f"INOA: {len(inoa)} linha(s), {inoa['ativo'].nunique()} ativo(s) · "
            f"{eventos['ativo'].nunique()} com evento · {resgates['ativo'].nunique()} resgate(s) antecipado(s)", "ok")

    avisos = [f"{a}: tipo \"{t}\" sem tradução ({P.NOME_TIPOS})"
              for a, t in nao_mapeados[["ativo", "tipo"]].drop_duplicates().itertuples(index=False)]
    ativos_ok, ruins = ativos_seguros(set(eventos["ativo"]) | set(resgates["ativo"]))
    avisos += [f"{a}: código fora do padrão, não consultado" for a in ruins]
    for aviso in avisos:
        ctx.log(aviso, "warn")
    eventos = eventos[eventos["ativo"].isin(ativos_ok)]
    resgates = resgates[resgates["ativo"].isin(ativos_ok)]
    ctx.progress(74)

    resumo_bases, todos_resgates, arquivos = {}, [], []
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
            upload = S.gravar_upload(resultado_tf.fluxo_tratado, base, pasta_upload, ini, fim, exp)
            arquivos += [p for p in (upload, Path(depois)) if p]
        else:
            S.gravar_upload(None, base, pasta_upload, ini, fim, exp)   # apaga upload INOA velho
        comp = S.gravar_comparacao(res, pasta_saida / P.PASTA_SAIDA_INOA / base, ini, fim)
        arquivos.append(comp)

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
    arq_resgates = S.gravar_resgates(lista_resgates, S.pasta_resgates(pasta_saida), ini, fim)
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
        "linhas": int(len(inoa)),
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
