"""
Queries do complemento INOA (Athena).

QUERY_INOA: eventos do INOA no período (a sua query, com o período no lugar do dia fixo).
    {data_de}  {data_ate}   aaaa-mm-dd, inclusive (filtra pela "data original")
    O PARTITION BY não tem a "taxa": assim fica só a última atualização de cada evento.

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
