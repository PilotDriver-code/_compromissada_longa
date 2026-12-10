# Eventos SAC + INOA: cópia, contagem por ativo e tipo do evento

Os 2 arquivos abaixo são **substituídos inteiros**: abra o arquivo, apague tudo e cole o código da seção.

O que muda:

- **Copiar** na janela dos Incluídos (e na dos Resgates, que usa a mesma janela):
  - **duplo clique** numa célula: copia o valor (ex.: o código do ativo);
  - **Ctrl+C**: copia as linhas marcadas (Ctrl/Shift + clique marca várias);
  - **botão direito**: Copiar ativo · Copiar linha(s) marcada(s) · Copiar só os ativos · Copiar lista;
  - botão **Copiar lista**: as linhas visíveis (respeita o filtro de base) com cabeçalho.
  - Tudo sai separado por TAB, então cola direto no Excel em colunas. O rodapé mostra "✓ Copiado: ...".
- **Contagem por ativo**: o quadro "Incluídos pelo INOA", o número da janela e os filtros por base contam
  **ativos**, não lastros. Um ativo em LZ e XZ conta 1 vez no total (e 1 em cada base no filtro).
  O quadro "Já no SAC" também passou a contar ativos. As tabelas do console continuam em lastros.
- **Coluna "Tipo do evento"** na janela dos Incluídos (Juros + Amortização, Vencimento...), igual ao Excel.

| # | Arquivo | Ação |
|---|---|---|
| 1 | `tasks\eventos_sac\eventos_inoa.py` | substituir inteiro |
| 2 | `app\pages\eventos_sac.py` | substituir inteiro |

---

## 1. `tasks\eventos_sac\eventos_inoa.py`

Contagem por ativo (o mesmo ativo em 2 bases conta 1 vez) e o tipo do evento na lista dos incluídos.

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

        incluidos += [{"base": base, "ativo": c["ativo"], "lastro": c["lastro"], "tipos": c["tipos"], "data": c["data"]}
                      for c in res.comparacao if c["situacao"] == "INCLUIDO"]
        n_inc = len({c["lastro"] for c in res.comparacao if c["situacao"] == "INCLUIDO"})
        n_sac = len({c["lastro"] for c in res.comparacao if c["situacao"] == "SAC"})
        n_fora = len({c["lastro"] for c in res.comparacao if c["situacao"] not in ("INCLUIDO", "SAC")})
        resumo_bases[base] = {"incluidos": n_inc, "sac": n_sac, "fora": n_fora, "sem_posicao": res.sem_posicao,
                              # ativos (não lastros): o mesmo ativo em 2 bases conta 1 vez no total
                              "ativos_inc": {c["ativo"] for c in res.comparacao if c["situacao"] == "INCLUIDO"},
                              "ativos_sac": {c["ativo"] for c in res.comparacao if c["situacao"] == "SAC"}}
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
        "ja_sac": len(set().union(*[r["ativos_sac"] for r in resumo_bases.values()])),
        "incluidos": {b: len(r["ativos_inc"]) for b, r in resumo_bases.items()},
        "incluidos_total": len(set().union(*[r["ativos_inc"] for r in resumo_bases.values()])),
        "resgates": lista_resgates,
        "arquivo_resgates": str(arq_resgates),
        "avisos": avisos,
    })

    n_ativos_inc = holder["incluidos_total"]
    msg_inoa = (f"INOA: {n_ativos_inc} ativo(s) incluído(s) ({total_inc} lastro(s)), "
                f"{len(lista_resgates)} resgate(s) antecipado(s).")
    if falha_sac:
        raise Falha(f"{falha_sac} {msg_inoa}")
    return f"{msg_sac.rstrip('.')}. {msg_inoa}" if msg_sac else msg_inoa
```

---

## 2. `app\pages\eventos_sac.py`

Janela com cópia (duplo clique, Ctrl+C, botão direito e "Copiar lista"), contagem por ativo e a coluna "Tipo do evento".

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
from ..qt import QtCore, QtGui, QtWidgets, Qt, Signal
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
                 botao: tuple[str, str, object] | None = None, negrito: int = 0, centro: tuple = (),
                 col_ativo: int = 0):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(True)
        self._bases_por_linha = bases_por_linha
        self._colunas, self._linhas, self._col_ativo = colunas, linhas, col_ativo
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
        n_ativos = len({str(lin[col_ativo]) for lin in linhas})
        cnt = W.QLabel(f"{n_ativos} ativo{'s' if n_ativos != 1 else ''}")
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
        def ativos(filtro):   # contagem por ATIVO: o mesmo ativo em 2 lastros/bases conta 1 vez
            return len({str(lin[col_ativo]) for lin, bs in zip(linhas, bases_por_linha) if filtro(bs)})
        self.filtros.contar(0, {"Todos": ativos(lambda bs: True), **{b: ativos(lambda bs, b=b: b in bs) for b in todas}})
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
        # cópia: Ctrl+C (linhas marcadas), duplo clique (célula), botão direito (ativo / linha / tudo)
        self.tb.setSelectionMode(W.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tb.setToolTip("Duplo clique copia a célula · Ctrl+C copia as linhas marcadas · botão direito: mais opções")
        self.tb.cellDoubleClicked.connect(lambda r, c: self._copiar(self.tb.item(r, c).text(), "célula"))
        self.tb.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tb.customContextMenuRequested.connect(self._menu)
        atalho = QtGui.QShortcut(QtGui.QKeySequence(QtGui.QKeySequence.StandardKey.Copy), self.tb)
        atalho.activated.connect(self._copiar_selecao)
        lay.addWidget(self.tb, 1)

        rod = W.QHBoxLayout()
        self._rodape = rodape
        self.lb_rodape = label(rodape, "Hint")
        rod.addWidget(self.lb_rodape, 1)
        bt_copiar = W.QPushButton("Copiar lista")
        bt_copiar.setCursor(Qt.CursorShape.PointingHandCursor)
        bt_copiar.setToolTip("Copia as linhas visíveis, com cabeçalho (cola direto no Excel)")
        bt_copiar.setStyleSheet(f"background:transparent; color:{t['ink']}; border:1px solid {t['border']};"
                                f"border-radius:8px; padding:7px 14px; font-weight:600;")
        bt_copiar.clicked.connect(self._copiar_tudo)
        rod.addWidget(bt_copiar)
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

    # ---- cópia (texto separado por TAB: cola direto no Excel) ----
    def _linhas_visiveis(self) -> list[int]:
        return [r for r in range(self.tb.rowCount()) if not self.tb.isRowHidden(r)]

    def _texto(self, linhas: list[int], cabecalho: bool) -> str:
        saida = ["\t".join(self._colunas)] if cabecalho else []
        saida += ["\t".join(str(v) for v in self._linhas[r]) for r in linhas]
        return "\n".join(saida)

    def _copiar(self, texto: str, oque: str):
        QtWidgets.QApplication.clipboard().setText(texto)
        curto = texto if len(texto) <= 40 and "\n" not in texto else oque
        self.lb_rodape.setText(f"✓ Copiado: {curto}")
        QtCore.QTimer.singleShot(2500, lambda: self.lb_rodape.setText(self._rodape))

    def _copiar_selecao(self):
        linhas = sorted({i.row() for i in self.tb.selectedIndexes() if not self.tb.isRowHidden(i.row())})
        if linhas:
            self._copiar(self._texto(linhas, False), f"{len(linhas)} linha(s)")

    def _copiar_tudo(self):
        linhas = self._linhas_visiveis()
        self._copiar(self._texto(linhas, True), f"{len(linhas)} linha(s) com cabeçalho")

    def _menu(self, pos):
        r = self.tb.rowAt(pos.y())
        menu = W.QMenu(self)
        if r >= 0:
            if not self.tb.item(r, 0).isSelected():
                self.tb.selectRow(r)
            ativo = str(self._linhas[r][self._col_ativo])
            menu.addAction(f"Copiar ativo  ({ativo})", lambda: self._copiar(ativo, "ativo"))
            menu.addAction("Copiar linha(s) marcada(s)", self._copiar_selecao)
            visiveis = self._linhas_visiveis()
            ativos = list(dict.fromkeys(str(self._linhas[i][self._col_ativo]) for i in visiveis))
            menu.addAction(f"Copiar só os ativos ({len(ativos)})",
                           lambda: self._copiar("\n".join(ativos), f"{len(ativos)} ativo(s)"))
            menu.addSeparator()
        menu.addAction("Copiar lista (com cabeçalho)", self._copiar_tudo)
        menu.exec(self.tb.viewport().mapToGlobal(pos))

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
        self.t_sac.set(r.get("ja_sac", 0), "ativos · o SAC vale")
        self.t_inc.set(r.get("incluidos_total", 0), " · ".join(f"{b} {n}" for b, n in inc.items()) or "nenhum")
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
            "Ativos que só o INOA trouxe: cada lastro ganhou J + I mínimos e vai para o fluxo_INOA_<BASE>.txt.",
            ["Base", "Ativo", "Lastro", "Tipo do evento", "Data"], [60, 130, 90, 0, 100], 3,
            [[x["base"], x["ativo"], x["lastro"], x.get("tipos", ""), x["data"].strftime("%d/%m/%Y")] for x in inc],
            [[x["base"]] for x in inc], "Eventos SAC\\Upload\\<BASE>",
            ("Abrir pasta", "folder", lambda: open_path(upload)),
            negrito=1, centro=(0, 4), col_ativo=1,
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

1. Rode com o INOA ligado e clique em **Incluídos pelo INOA → Ver ›**.
2. Confira a coluna **Tipo do evento** e o número de **ativos** no topo da janela.
3. Dê duplo clique num ativo e cole no Notepad: vem só o código.
4. Clique em **Copiar lista** e cole no Excel: vem com cabeçalho, uma coluna por campo.
5. Se um ativo estiver em duas bases, ele aparece em duas linhas (uma por lastro), mas conta 1 vez no quadro.
