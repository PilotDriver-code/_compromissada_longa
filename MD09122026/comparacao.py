"""
Comparação INOA x SAC, por base.

Ordem (para cada ativo + data do INOA):
  1. O ativo tem lastro com posição na base?          não -> SEM POSIÇÃO (só conta)
  2. Algum lastro do ativo tem evento no SAC no período? sim -> JÁ NO SAC
     (o lastro com evento sobe pelo SAC e os irmãos recebem J + I pela R5 do SAC)
  3. Senão -> SÓ NO INOA: cada lastro do ativo ganha um J mínimo na data do INOA.
     O fluxo completo passa pelo processar_eventos do SAC (CASO_1 inclui o I mínimo,
     separações, validação da soma de I = 100).

Depois do tratamento, a situação de cada lastro incluído vem de onde ele caiu:
  Fluxo Tratado -> INCLUÍDO (vai para o upload INOA); as demais abas -> fora do upload.
"""

from dataclasses import dataclass, field

import pandas as pd

from . import parametros as P

SITUACOES = {
    "INCLUIDO": ("Incluído", "accent"),
    "SAC": ("Já no SAC", "ok"),
    "SEM_POSICAO": ("Sem posição", "info"),
    "VENCENDO": ("Vencendo", "warn"),
    "DIVERGENCIA": ("Divergência amort.", "error"),
    "TITULO_PUBLICO": ("Título público", "info"),
    "COMPROMISSADA": ("Compromissada", "info"),
    "FORA_ANALISE": ("Fora da análise", "info"),
    "PENDENCIA": ("Pendência", "error"),
    "SEM_ALTERACAO": ("Sem alteração", "info"),
}


def norm_lastro(v) -> str:
    try:
        f = float(v)
        if f.is_integer():
            return str(int(f))
    except (TypeError, ValueError):
        pass
    return str(v).strip()


def _datas(serie: pd.Series) -> pd.Series:
    s = pd.to_datetime(serie, errors="coerce")
    if getattr(s.dt, "tz", None) is not None:
        s = s.dt.tz_localize(None)
    return s.dt.normalize()


@dataclass
class ResultadoBase:
    base: str
    comparacao: list = field(default_factory=list)   # dicts: base, ativo, lastro, data, tipos, situacao, obs
    df_inclusao: pd.DataFrame = field(default_factory=pd.DataFrame)
    avisos: list = field(default_factory=list)       # textos
    sem_posicao: int = 0                             # ativos sem lastro com posição na base

    def contar(self, situacao: str) -> int:
        return sum(1 for c in self.comparacao if c["situacao"] == situacao)


def preparar_fluxo(fluxo: pd.DataFrame) -> pd.DataFrame:
    if fluxo is None or fluxo.empty:
        return pd.DataFrame(columns=["codigo_lastro", "data_evento", "sigla_evento", "percentual_juros_evento",
                                     "codigo_clearing", "data_vencimento"])
    f = fluxo.copy()
    f.columns = [str(c).strip().lower() for c in f.columns]
    f["codigo_clearing"] = f["codigo_clearing"].astype("string").str.strip().str.upper()
    f["_lastro"] = f["codigo_lastro"].map(norm_lastro)
    f["_data"] = _datas(f["data_evento"])
    return f


def comparar(base: str, eventos: pd.DataFrame, fluxo: pd.DataFrame, ini, fim, minimo: float) -> ResultadoBase:
    """eventos: INOA já traduzido (ativo, data, tipo, categoria). fluxo: retorno da QUERY_INOA_FLUXO."""
    ini, fim = pd.Timestamp(ini).normalize(), pd.Timestamp(fim).normalize()
    res = ResultadoBase(base)
    f = preparar_fluxo(fluxo)
    novas = []
    incluir = set()

    for (ativo, data), g in eventos.groupby(["ativo", "data"], sort=True):
        cats = [c for c in ("JUROS", "AMORTIZACAO", "VENCIMENTO") if c in set(g["categoria"])]
        tipos = " + ".join(P.ROTULO[c] for c in cats)
        linhas = f[f["codigo_clearing"] == ativo]
        lastros = list(dict.fromkeys(linhas["_lastro"]))
        if not lastros:
            res.sem_posicao += 1
            continue

        # Vencimento: confere com o cadastro
        if "VENCIMENTO" in cats and "data_vencimento" in linhas.columns:
            venc = _datas(linhas.drop_duplicates("_lastro")["data_vencimento"]).dropna().unique()
            difs = [v for v in venc if pd.Timestamp(v) != pd.Timestamp(data).normalize()]
            if difs:
                res.avisos.append(f"{ativo}: Maturity no INOA em {pd.Timestamp(data):%d/%m/%Y}, vencimento no "
                                  f"cadastro {', '.join(f'{pd.Timestamp(v):%d/%m/%Y}' for v in difs)}")

        no_sac = linhas[linhas["_data"].between(ini, fim) & linhas["sigla_evento"].notna()]
        for lastro in lastros:
            c = {"base": base, "ativo": ativo, "lastro": lastro, "data": pd.Timestamp(data), "tipos": tipos,
                 "situacao": "SAC", "obs": ""}
            if not no_sac.empty:
                if lastro not in set(no_sac["_lastro"]):
                    c["obs"] = "Irmão já tratado pelo SAC"
                elif not (no_sac[no_sac["_lastro"] == lastro]["_data"] == pd.Timestamp(data).normalize()).any():
                    c["obs"] = "SAC com evento em outra data do período"
            else:
                c["situacao"] = "INCLUIDO"     # provisório: confirmado depois do tratamento
                incluir.add(lastro)
                modelo = linhas[linhas["_lastro"] == lastro].iloc[0]
                nova = {k: modelo[k] for k in modelo.index if not str(k).startswith("_")}
                nova.update({"data_evento": pd.Timestamp(data), "sigla_evento": "J",
                             "percentual_juros_evento": minimo, "origem_selecao": "INOA"})
                novas.append(nova)
            res.comparacao.append(c)

    if incluir:
        base_inc = f[f["_lastro"].isin(incluir) & f["sigla_evento"].notna()]
        df = pd.concat([base_inc, pd.DataFrame(novas)], ignore_index=True)
        df = df[[c for c in df.columns if not c.startswith("_")]]
        df["origem_selecao"] = "INOA"
        res.df_inclusao = df.sort_values(["codigo_clearing", "codigo_lastro", "data_evento"]).reset_index(drop=True)
    return res


def classificar(res: ResultadoBase, resultado_tf, col_lastro: str = "codigo_lastro") -> None:
    """Depois do processar_eventos: em que aba cada lastro incluído caiu."""
    def conj(df):
        if df is None or getattr(df, "empty", True) or col_lastro not in df.columns:
            return set()
        return set(df[col_lastro].map(norm_lastro))

    onde = [
        ("INCLUIDO", conj(resultado_tf.fluxo_tratado), ""),
        ("DIVERGENCIA", conj(resultado_tf.fluxo_divergencia), "Soma de I diferente de 100"),
        ("VENCENDO", conj(resultado_tf.fluxo_vencendo), "Aba Lastros Vencendo"),
        ("TITULO_PUBLICO", conj(resultado_tf.fluxo_titulos_publicos), "Aba Títulos Públicos"),
        ("COMPROMISSADA", conj(resultado_tf.fluxo_compromissadas), "Aba Compromissadas"),
        ("FORA_ANALISE", conj(resultado_tf.fluxo_fora_analise), "Tipo de ativo fora do filtros.json"),
        ("PENDENCIA", conj(resultado_tf.fluxo_pendencias) | conj(resultado_tf.pendencias), "Aba Pendências"),
        ("SEM_ALTERACAO", conj(resultado_tf.fluxo_sem_alteracao), "Sem alteração"),
    ]
    for c in res.comparacao:
        if c["situacao"] != "INCLUIDO":
            continue
        for situacao, lastros, obs in onde:
            if c["lastro"] in lastros:
                c["situacao"], c["obs"] = situacao, obs
                break


def resgates_da_base(base: str, resgates: pd.DataFrame, fluxo: pd.DataFrame) -> list[dict]:
    """TotalEarlyRedemption em ativos com lastro com posição na base."""
    f = preparar_fluxo(fluxo)
    saida = []
    for (ativo, data), g in resgates.groupby(["ativo", "data"], sort=True):
        lastros = list(dict.fromkeys(f.loc[f["codigo_clearing"] == ativo, "_lastro"]))
        if lastros:
            saida.append({"ativo": ativo, "data": pd.Timestamp(data), "atualizacao": g["atualizacao"].max(),
                          "base": base, "lastros": lastros})
    return saida


def juntar_resgates(itens: list[dict]) -> list[dict]:
    """Um item por ativo + data, com as bases e os lastros juntos."""
    juntos: dict = {}
    for r in itens:
        k = (r["ativo"], r["data"])
        j = juntos.setdefault(k, {"ativo": r["ativo"], "data": r["data"], "atualizacao": r["atualizacao"],
                                  "bases": [], "lastros": []})
        j["bases"].append(r["base"])
        j["lastros"] += [l for l in r["lastros"] if l not in j["lastros"]]
        if pd.notna(r["atualizacao"]) and (pd.isna(j["atualizacao"]) or r["atualizacao"] > j["atualizacao"]):
            j["atualizacao"] = r["atualizacao"]
    return sorted(juntos.values(), key=lambda x: (x["data"], x["ativo"]))
