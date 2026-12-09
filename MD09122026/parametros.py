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
TIPOS_PADRAO = {
    "InterestPayment": "JUROS",
    "Amortization": "AMORTIZACAO",
    "ExtraordinaryAmortization": "AMORTIZACAO",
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
