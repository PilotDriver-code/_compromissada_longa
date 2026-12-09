"""Arquivos do complemento INOA: upload, Excel de comparação e lista de resgates."""

import csv
from pathlib import Path

import pandas as pd

from app.worker import Falha
from core import configuracoes as cfg
from . import parametros as P
from .comparacao import SITUACOES


def sufixo(ini, fim) -> str:
    return f"{pd.Timestamp(ini):%Y-%m-%d}_a_{pd.Timestamp(fim):%Y-%m-%d}"


def pasta_resgates(pasta_saida: Path) -> Path:
    """setup\\Eventos SAC\\Resgates (ou "eventos_resgates" do config, se existir)."""
    try:
        pasta = cfg.pasta("eventos_resgates")
    except KeyError:
        pasta = Path(pasta_saida).parent / "Resgates"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def gravar_upload(fluxo_tratado: pd.DataFrame, base: str, pasta_upload, ini, fim, exp) -> Path | None:
    """<Upload>\\<BASE>\\fluxo_INOA_<BASE>_<ini>_a_<fim>.txt, no mesmo layout do upload do SAC."""
    pasta = Path(pasta_upload) / base
    caminho = pasta / f"{P.PREFIXO_UPLOAD}_{base}_{sufixo(ini, fim)}.txt"
    if fluxo_tratado is None or fluxo_tratado.empty:
        if caminho.exists():
            caminho.unlink()               # não deixa upload velho de outra execução
        return None
    pasta.mkdir(parents=True, exist_ok=True)
    conteudo = exp.TXT_QUEBRA_LINHA.join(exp.linhas_txt(fluxo_tratado)) + exp.TXT_QUEBRA_LINHA
    try:
        with open(caminho, "w", encoding=exp.TXT_CODIFICACAO, newline="") as fh:
            fh.write(conteudo)
    except PermissionError:
        raise Falha(f"Não foi possível gravar {caminho.name}. Se ele estiver aberto, feche e tente de novo.") from None
    return caminho


def gravar_comparacao(res, pasta: Path, ini, fim) -> Path:
    """INOA_<BASE>_<ini>_a_<fim>.xlsx: aba Comparação (todos os lastros) e aba Avisos."""
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / f"INOA_{res.base}_{sufixo(ini, fim)}.xlsx"
    comp = pd.DataFrame([{
        "Base": c["base"], "Ativo": c["ativo"], "Lastro": c["lastro"], "Data INOA": c["data"].strftime("%d/%m/%Y"),
        "Tipos no INOA": c["tipos"], "Situação": SITUACOES[c["situacao"]][0], "Observação": c["obs"],
    } for c in res.comparacao], columns=["Base", "Ativo", "Lastro", "Data INOA", "Tipos no INOA", "Situação", "Observação"])
    avisos = pd.DataFrame({"Aviso": res.avisos})
    try:
        with pd.ExcelWriter(caminho, engine="openpyxl") as xl:
            comp.to_excel(xl, sheet_name="Comparação", index=False)
            avisos.to_excel(xl, sheet_name="Avisos", index=False)
            for ws in xl.book.worksheets:
                for col in ws.columns:
                    larg = max((len(str(c.value)) for c in col if c.value is not None), default=8)
                    ws.column_dimensions[col[0].column_letter].width = min(larg + 3, 60)
    except PermissionError:
        raise Falha(f"Não foi possível gravar {caminho.name}. Se ele estiver aberto, feche e tente de novo.") from None
    return caminho


def gravar_resgates(resgates: list[dict], pasta: Path, ini, fim) -> Path:
    """RESGATES_<ini>_a_<fim>.csv (separador ";"), lido pela futura tela de Resgate antecipado."""
    caminho = pasta / P.NOME_RESGATES.format(sufixo=sufixo(ini, fim))
    try:
        with open(caminho, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(["ativo", "data", "ultima_atualizacao", "bases", "lastros"])
            for r in resgates:
                w.writerow([r["ativo"], r["data"].strftime("%d/%m/%Y"),
                            "" if pd.isna(r["atualizacao"]) else pd.Timestamp(r["atualizacao"]).strftime("%d/%m/%Y %H:%M"),
                            ", ".join(r["bases"]), ", ".join(r["lastros"])])
    except PermissionError:
        raise Falha(f"Não foi possível gravar {caminho.name}. Se ele estiver aberto, feche e tente de novo.") from None
    return caminho
