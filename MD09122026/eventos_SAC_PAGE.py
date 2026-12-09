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
        super().__init__(titulo, tom)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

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
        self.setStyleSheet(f"QFrame#Panel {{ border: 1px solid {t['warn']}; }}" if getattr(self, "_ativo", False) else "")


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


class ResgatesDialog(W.QDialog):
    """Janela central com todos os resgates antecipados."""

    def __init__(self, parent, resgates: list[dict], arquivo: str, periodo: str):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(True)
        self.resgates, self.arquivo = resgates, arquivo
        t = theme.current()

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
        dot.setStyleSheet(f"background:{t['warn']}; border-radius:4px;")
        tit = label("Resgates antecipados", "PanelTitle")
        cnt = W.QLabel(str(len(resgates)))
        cnt.setStyleSheet(f"background:{t['warn_soft']}; color:{t['warn']}; border-radius:9px; padding:1px 8px; font-weight:700;")
        fechar_x = W.QPushButton("✕")
        fechar_x.setFlat(True)
        fechar_x.setCursor(Qt.CursorShape.PointingHandCursor)
        fechar_x.setStyleSheet(f"color:{t['ink_muted']}; border:none; font-size:14px; padding:2px 6px;")
        fechar_x.clicked.connect(self.reject)
        for w_ in (dot, tit, cnt):
            topo.addWidget(w_)
        topo.addStretch(1)
        topo.addWidget(fechar_x)
        lay.addLayout(topo)

        lay.addWidget(label(f"TotalEarlyRedemption do INOA em ativos com posição, {periodo}. Não entram no upload; "
                            "ficam guardados para a tela de Resgate antecipado.", "Hint", wrap=True))

        bases = sorted({b for r in resgates for b in r["bases"]}, key=lambda b: _bases().index(b) if b in _bases() else 9)
        self.filtros = Filtros([["Todos"] + bases], [True])
        self.filtros.contar(0, {"Todos": len(resgates), **{b: sum(1 for r in resgates if b in r["bases"]) for b in bases}})
        self.filtros.changed.connect(self._filtrar)
        lay.addWidget(self.filtros)

        self.tb = nova_tabela(["Ativo", "Data", "Bases", "Lastros", "Atualizado"])
        estilo_tabela(self.tb)
        larguras(self.tb, [130, 100, 100, 0, 120], 3)
        self.tb.setRowCount(len(resgates))
        for r, x in enumerate(resgates):
            linha = [item(x["ativo"], negrito=True), item(x["data"].strftime("%d/%m/%Y"), AL_C),
                     item(", ".join(x["bases"]), AL_C), item(", ".join(x["lastros"])),
                     item("" if x["atualizacao"] is None or str(x["atualizacao"]) == "NaT"
                          else x["atualizacao"].strftime("%d/%m %H:%M"), AL_C)]
            for c, it in enumerate(linha):
                self.tb.setItem(r, c, it)
        self.tb.setMinimumHeight(min(10, max(3, len(resgates))) * 31 + 34)
        lay.addWidget(self.tb, 1)

        rod = W.QHBoxLayout()
        rod.addWidget(label(str(arquivo), "Hint"), 1)
        bt_csv = GhostButton("Abrir CSV", "external")
        bt_csv.clicked.connect(lambda: open_path(Path(self.arquivo)))
        bt_ok = W.QPushButton("Fechar")
        bt_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        bt_ok.setStyleSheet(f"background:{t['accent']}; color:#fff; border:none; border-radius:8px;"
                            f"padding:8px 18px; font-weight:600;")
        bt_ok.clicked.connect(self.accept)
        rod.addWidget(bt_csv)
        rod.addWidget(bt_ok)
        lay.addLayout(rod)
        self.resize(780, min(620, 260 + 31 * len(resgates)))

    def _filtrar(self):
        base = self.filtros.escolha(0)
        for r, x in enumerate(self.resgates):
            self.tb.setRowHidden(r, base not in (None, "Todos") and base not in x["bases"])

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
        self.t_inc = StatTile("Incluídos pelo INOA", "accent")
        self.t_resg = TileClicavel("Resgates antecipados", "warn")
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
        self.t_inoa.set(r.get("ativos", 0), f"ativos no período · {r.get('linhas', 0)} linhas")
        self.t_sac.set(r.get("ja_sac", 0), "lastros · o SAC vale")
        self.t_inc.set(sum(inc.values()), " · ".join(f"{b} {n}" for b, n in inc.items()) or "nenhum")
        self.t_resg.set(len(r.get("resgates", [])), "para a tela de resgate · clique para ver")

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
                     item("" if str(x["atualizacao"]) == "NaT" else x["atualizacao"].strftime("%d/%m %H:%M"), AL_C)]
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
            return
        ResgatesDialog(self, self._resgates, self._arquivo_resgates, self._periodo).exec_central()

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
        self._resgates = []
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
        self._preencher_box()
        self._mostrar_box(bool(self._resgates))
