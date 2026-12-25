"""Leitura da planilha e cálculo dos indicadores de cada modelo.

Este módulo não conhece HTTP: recebe os bytes do arquivo e devolve um
dicionário pronto para virar JSON. Assim dá para testar o cálculo sem
subir o servidor.
"""

import io
import unicodedata
from datetime import timedelta

import pandas as pd

from modelos import MODELOS

MESES = ["jan", "fev", "mar", "abr", "mai", "jun",
         "jul", "ago", "set", "out", "nov", "dez"]


class ErroPlanilha(ValueError):
    """Erro de conteúdo da planilha, com mensagem segura para o usuário."""


def _normalizar_texto(texto):
    """Minúsculas, sem acento e sem espaços nas pontas."""
    texto = unicodedata.normalize("NFKD", str(texto))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return texto.strip().lower()


def ler_planilha(conteudo, nome_arquivo):
    """Lê .xlsx ou .csv dos bytes recebidos e devolve um DataFrame."""
    nome = nome_arquivo.lower()
    try:
        if nome.endswith((".xlsx", ".xls")):
            return pd.read_excel(io.BytesIO(conteudo))
        if nome.endswith(".csv"):
            # Planilha brasileira costuma vir com ; e acento em latin-1.
            for separador, codificacao in [(";", "utf-8-sig"), (",", "utf-8-sig"),
                                           (";", "latin-1"), (",", "latin-1")]:
                try:
                    df = pd.read_csv(io.BytesIO(conteudo), sep=separador,
                                     encoding=codificacao)
                except (UnicodeDecodeError, pd.errors.ParserError):
                    continue
                if len(df.columns) > 1:
                    return df
            raise ErroPlanilha("Não consegui ler o CSV. Confira o separador e tente de novo.")
    except ErroPlanilha:
        raise
    except Exception:
        raise ErroPlanilha("Não consegui abrir o arquivo. Ele está corrompido ou protegido por senha?")
    raise ErroPlanilha("Formato não suportado. Envie um arquivo .xlsx ou .csv.")


def mapear_colunas(df, modelo_id):
    """Renomeia as colunas da planilha para os nomes internos do modelo."""
    modelo = MODELOS[modelo_id]
    mapa_alias = {}
    for campo, coluna in modelo["colunas"].items():
        for alias in coluna["aliases"]:
            mapa_alias[_normalizar_texto(alias)] = campo

    renomear = {}
    for coluna_original in df.columns:
        campo = mapa_alias.get(_normalizar_texto(coluna_original))
        if campo and campo not in renomear.values():
            renomear[coluna_original] = campo
    df = df.rename(columns=renomear)

    faltando = [
        coluna["rotulo"]
        for campo, coluna in modelo["colunas"].items()
        if coluna["obrigatoria"] and campo not in df.columns
    ]
    if faltando:
        raise ErroPlanilha(
            "Faltam colunas obrigatórias na planilha: " + ", ".join(faltando) + "."
        )
    if df.empty:
        raise ErroPlanilha("A planilha não tem nenhuma linha de dados.")
    return df


def _numero(serie):
    """Converte para número aceitando formato brasileiro (1.234,56)."""
    if serie.dtype == object:
        texto = serie.astype(str).str.replace("R$", "", regex=False).str.strip()
        # Com vírgula é formato brasileiro (1.234,56); sem, é decimal comum.
        brasileiro = texto.str.contains(",", regex=False)
        texto = texto.where(
            ~brasileiro,
            texto.str.replace(".", "", regex=False).str.replace(",", ".", regex=False),
        )
        serie = texto
    return pd.to_numeric(serie, errors="coerce").fillna(0)


def _data(serie):
    return pd.to_datetime(serie, errors="coerce", dayfirst=True)


def _por_mes(datas, valores):
    """Soma por ano-mês em ordem cronológica (jan/2025 ≠ jan/2026)."""
    agrupado = valores.groupby(datas.dt.to_period("M")).sum().sort_index()
    rotulos = [f"{MESES[periodo.month - 1]}/{str(periodo.year)[2:]}"
               for periodo in agrupado.index]
    return rotulos, [round(float(v), 2) for v in agrupado.values]


def _ranking(categorias, valores, limite=8):
    agrupado = valores.groupby(categorias).sum().sort_values(ascending=False)
    agrupado = agrupado.head(limite)
    return ([str(i) for i in agrupado.index],
            [round(float(v), 2) for v in agrupado.values])


def _grafico(titulo, tipo, rotulos, series):
    return {"titulo": titulo, "tipo": tipo, "rotulos": rotulos,
            "series": [{"nome": nome, "valores": valores}
                       for nome, valores in series]}


def _kpi(rotulo, valor, formato="numero"):
    return {"rotulo": rotulo, "valor": valor, "formato": formato}


def _tabela(df, colunas, limite=50):
    presentes = [c for c in colunas if c in df.columns]
    linhas = []
    for _, linha in df.head(limite).iterrows():
        registro = []
        for coluna in presentes:
            valor = linha[coluna]
            if pd.isna(valor):
                registro.append("")
            elif isinstance(valor, pd.Timestamp):
                registro.append(valor.strftime("%d/%m/%Y"))
            elif isinstance(valor, float):
                registro.append(round(valor, 2))
            else:
                registro.append(str(valor))
        linhas.append(registro)
    return {"colunas": [MODELOS_ROTULOS.get(c, c) for c in presentes],
            "linhas": linhas, "total_linhas": int(len(df))}


MODELOS_ROTULOS = {
    campo: coluna["rotulo"]
    for modelo in MODELOS.values()
    for campo, coluna in modelo["colunas"].items()
}


def _dashboard_vendas(df):
    df["valor"] = _numero(df["valor"])
    df["data"] = _data(df["data"])
    df = df.dropna(subset=["data"])
    if df.empty:
        raise ErroPlanilha("Nenhuma data válida encontrada na coluna Data.")
    if "quantidade" in df.columns:
        df["quantidade"] = _numero(df["quantidade"])
    else:
        df["quantidade"] = 1

    receita = float(df["valor"].sum())
    kpis = [
        _kpi("Receita total", round(receita, 2), "moeda"),
        _kpi("Vendas realizadas", int(len(df))),
        _kpi("Itens vendidos", int(df["quantidade"].sum())),
        _kpi("Ticket médio", round(receita / len(df), 2), "moeda"),
    ]

    graficos = []
    rotulos, valores = _por_mes(df["data"], df["valor"])
    graficos.append(_grafico("Receita por mês", "linha", rotulos,
                             [("Receita", valores)]))
    for campo, titulo, tipo in [("categoria", "Receita por categoria", "rosca"),
                                ("vendedor", "Receita por vendedor", "barra"),
                                ("regiao", "Receita por região", "barra")]:
        if campo in df.columns:
            rotulos, valores = _ranking(df[campo].fillna("Não informado"), df["valor"])
            graficos.append(_grafico(titulo, tipo, rotulos, [("Receita", valores)]))

    produtos = (df.groupby("produto")
                .agg(quantidade=("quantidade", "sum"), receita=("valor", "sum"))
                .sort_values("receita", ascending=False).head(10).reset_index())
    tabela = {"colunas": ["Produto", "Quantidade", "Receita"],
              "linhas": [[str(p), int(q), round(float(r), 2)]
                         for p, q, r in produtos.itertuples(index=False)],
              "total_linhas": int(len(produtos))}
    return kpis, graficos, tabela


def _dashboard_contabilidade(df):
    df["valor"] = _numero(df["valor"]).abs()
    df["data"] = _data(df["data"])
    df = df.dropna(subset=["data"])
    if df.empty:
        raise ErroPlanilha("Nenhuma data válida encontrada na coluna Data.")

    tipo = df["tipo"].map(_normalizar_texto)
    eh_receita = tipo.isin(["receita", "entrada", "credito", "r"])
    eh_despesa = tipo.isin(["despesa", "saida", "debito", "d"])
    if not (eh_receita | eh_despesa).any():
        raise ErroPlanilha(
            "A coluna Tipo precisa indicar Receita ou Despesa em cada lançamento.")

    receitas = float(df.loc[eh_receita, "valor"].sum())
    despesas = float(df.loc[eh_despesa, "valor"].sum())
    kpis = [
        _kpi("Receitas", round(receitas, 2), "moeda"),
        _kpi("Despesas", round(despesas, 2), "moeda"),
        _kpi("Saldo do período", round(receitas - despesas, 2), "moeda"),
        _kpi("Lançamentos", int(len(df))),
    ]

    rotulos_r, valores_r = _por_mes(df.loc[eh_receita, "data"],
                                    df.loc[eh_receita, "valor"])
    rotulos_d, valores_d = _por_mes(df.loc[eh_despesa, "data"],
                                    df.loc[eh_despesa, "valor"])
    meses = sorted(set(rotulos_r) | set(rotulos_d),
                   key=lambda r: (int(r.split("/")[1]), MESES.index(r.split("/")[0])))
    mapa_r, mapa_d = dict(zip(rotulos_r, valores_r)), dict(zip(rotulos_d, valores_d))
    graficos = [_grafico("Receitas x despesas por mês", "barra", meses,
                         [("Receitas", [mapa_r.get(m, 0) for m in meses]),
                          ("Despesas", [mapa_d.get(m, 0) for m in meses])])]
    if "categoria" in df.columns and eh_despesa.any():
        rotulos, valores = _ranking(
            df.loc[eh_despesa, "categoria"].fillna("Não informado"),
            df.loc[eh_despesa, "valor"])
        graficos.append(_grafico("Despesas por categoria", "rosca", rotulos,
                                 [("Despesas", valores)]))

    tabela = _tabela(df.sort_values("data", ascending=False),
                     ["data", "descricao", "categoria", "tipo", "valor"])
    return kpis, graficos, tabela


def _dashboard_advocacia(df):
    if "honorarios" in df.columns:
        df["honorarios"] = _numero(df["honorarios"])
    else:
        df["honorarios"] = 0
    if "status" not in df.columns:
        df["status"] = "Não informado"
    status = df["status"].map(_normalizar_texto)
    ativos = ~status.isin(["encerrado", "concluido", "arquivado", "finalizado"])

    prazos_proximos = 0
    tabela_df = df
    if "prazo" in df.columns:
        df["prazo"] = _data(df["prazo"])
        hoje = pd.Timestamp.today().normalize()
        proximos = df[(df["prazo"] >= hoje) &
                      (df["prazo"] <= hoje + timedelta(days=30)) & ativos]
        prazos_proximos = int(len(proximos))
        tabela_df = proximos.sort_values("prazo")

    kpis = [
        _kpi("Processos cadastrados", int(len(df))),
        _kpi("Processos ativos", int(ativos.sum())),
        _kpi("Honorários previstos", round(float(df["honorarios"].sum()), 2), "moeda"),
        _kpi("Prazos nos próximos 30 dias", prazos_proximos),
    ]

    graficos = []
    contagem_status = df["status"].fillna("Não informado").value_counts()
    graficos.append(_grafico("Processos por status", "rosca",
                             [str(i) for i in contagem_status.index],
                             [("Processos", [int(v) for v in contagem_status.values])]))
    if "area" in df.columns:
        rotulos, valores = _ranking(df["area"].fillna("Não informado"),
                                    df["honorarios"])
        graficos.append(_grafico("Honorários por área", "barra", rotulos,
                                 [("Honorários", valores)]))

    tabela = _tabela(tabela_df, ["processo", "cliente", "area", "status",
                                 "prazo", "honorarios"])
    tabela["titulo"] = ("Próximos prazos (30 dias)" if "prazo" in df.columns
                        else "Processos")
    return kpis, graficos, tabela


def _dashboard_financeiro(df):
    df["valor"] = _numero(df["valor"]).abs()
    df["data"] = _data(df["data"])
    df = df.dropna(subset=["data"])
    if df.empty:
        raise ErroPlanilha("Nenhuma data válida encontrada na coluna Vencimento.")

    tipo = df["tipo"].map(_normalizar_texto)
    eh_receber = tipo.isin(["receber", "a receber", "receita", "entrada", "credito"])
    eh_pagar = tipo.isin(["pagar", "a pagar", "despesa", "saida", "debito"])
    if not (eh_receber | eh_pagar).any():
        raise ErroPlanilha(
            "A coluna Tipo precisa indicar Pagar ou Receber em cada conta.")

    if "status" in df.columns:
        status = df["status"].map(_normalizar_texto)
        quitado = status.isin(["pago", "recebido", "quitado", "baixado", "sim"])
    else:
        quitado = pd.Series(False, index=df.index)
    hoje = pd.Timestamp.today().normalize()
    vencido = (~quitado) & (df["data"] < hoje)

    a_receber = float(df.loc[eh_receber & ~quitado, "valor"].sum())
    a_pagar = float(df.loc[eh_pagar & ~quitado, "valor"].sum())
    kpis = [
        _kpi("A receber (em aberto)", round(a_receber, 2), "moeda"),
        _kpi("A pagar (em aberto)", round(a_pagar, 2), "moeda"),
        _kpi("Saldo previsto", round(a_receber - a_pagar, 2), "moeda"),
        _kpi("Contas vencidas", int(vencido.sum())),
    ]

    rotulos_r, valores_r = _por_mes(df.loc[eh_receber, "data"],
                                    df.loc[eh_receber, "valor"])
    rotulos_p, valores_p = _por_mes(df.loc[eh_pagar, "data"],
                                    df.loc[eh_pagar, "valor"])
    meses = sorted(set(rotulos_r) | set(rotulos_p),
                   key=lambda r: (int(r.split("/")[1]), MESES.index(r.split("/")[0])))
    mapa_r, mapa_p = dict(zip(rotulos_r, valores_r)), dict(zip(rotulos_p, valores_p))
    graficos = [_grafico("A receber x a pagar por mês de vencimento", "barra", meses,
                         [("A receber", [mapa_r.get(m, 0) for m in meses]),
                          ("A pagar", [mapa_p.get(m, 0) for m in meses])])]
    if "categoria" in df.columns:
        rotulos, valores = _ranking(df["categoria"].fillna("Não informado"),
                                    df["valor"])
        graficos.append(_grafico("Valores por categoria", "rosca", rotulos,
                                 [("Valor", valores)]))

    pendentes = df[~quitado].sort_values("data")
    tabela = _tabela(pendentes, ["data", "descricao", "categoria", "tipo", "valor"])
    tabela["titulo"] = "Próximos vencimentos em aberto"
    return kpis, graficos, tabela


def _dashboard_estoque(df):
    df["quantidade"] = _numero(df["quantidade"])
    if "custo" in df.columns:
        df["custo"] = _numero(df["custo"])
    else:
        df["custo"] = 0
    if "estoque_minimo" in df.columns:
        df["estoque_minimo"] = _numero(df["estoque_minimo"])
    else:
        df["estoque_minimo"] = 0
    df["valor_estoque"] = df["quantidade"] * df["custo"]
    abaixo = df["quantidade"] < df["estoque_minimo"]
    zerados = df["quantidade"] <= 0

    kpis = [
        _kpi("Itens cadastrados", int(len(df))),
        _kpi("Unidades em estoque", int(df["quantidade"].sum())),
        _kpi("Valor em estoque", round(float(df["valor_estoque"].sum()), 2), "moeda"),
        _kpi("Abaixo do mínimo", int(abaixo.sum())),
    ]

    graficos = []
    if "categoria" in df.columns:
        rotulos, valores = _ranking(df["categoria"].fillna("Não informado"),
                                    df["valor_estoque"])
        graficos.append(_grafico("Valor em estoque por categoria", "rosca",
                                 rotulos, [("Valor", valores)]))
        rotulos, valores = _ranking(df["categoria"].fillna("Não informado"),
                                    df["quantidade"])
        graficos.append(_grafico("Unidades por categoria", "barra", rotulos,
                                 [("Unidades", valores)]))
    rotulos, valores = _ranking(df["produto"], df["valor_estoque"])
    graficos.append(_grafico("Produtos com maior valor parado", "barra", rotulos,
                             [("Valor", valores)]))

    reposicao = df[abaixo | zerados].sort_values("quantidade")
    if reposicao.empty:
        reposicao = df.sort_values("quantidade").head(10)
    tabela = _tabela(reposicao, ["produto", "categoria", "quantidade",
                                 "estoque_minimo", "fornecedor"])
    tabela["titulo"] = "Itens para reposição"
    return kpis, graficos, tabela


def _dashboard_rh(df):
    df["salario"] = _numero(df["salario"])
    if "status" not in df.columns:
        df["status"] = "Ativo"
    status = df["status"].map(_normalizar_texto)
    ativos = ~status.isin(["desligado", "demitido", "inativo", "encerrado"])
    folha = float(df.loc[ativos, "salario"].sum())
    total_ativos = int(ativos.sum())

    kpis = [
        _kpi("Funcionários cadastrados", int(len(df))),
        _kpi("Funcionários ativos", total_ativos),
        _kpi("Folha salarial mensal", round(folha, 2), "moeda"),
        _kpi("Salário médio (ativos)",
             round(folha / total_ativos, 2) if total_ativos else 0, "moeda"),
    ]

    graficos = []
    if "departamento" in df.columns:
        rotulos, valores = _ranking(
            df.loc[ativos, "departamento"].fillna("Não informado"),
            df.loc[ativos, "salario"])
        graficos.append(_grafico("Folha salarial por departamento", "barra",
                                 rotulos, [("Folha", valores)]))
        contagem = df.loc[ativos, "departamento"].fillna("Não informado").value_counts()
        graficos.append(_grafico("Funcionários ativos por departamento", "rosca",
                                 [str(i) for i in contagem.index],
                                 [("Funcionários", [int(v) for v in contagem.values])]))
    if "data_admissao" in df.columns:
        df["data_admissao"] = _data(df["data_admissao"])
        admissoes = df["data_admissao"].dropna()
        if not admissoes.empty:
            rotulos, valores = _por_mes(admissoes, pd.Series(1, index=admissoes.index))
            graficos.append(_grafico("Admissões por mês", "linha", rotulos,
                                     [("Admissões", valores)]))

    tabela = _tabela(df, ["funcionario", "departamento", "cargo",
                          "data_admissao", "salario", "status"])
    tabela["titulo"] = "Quadro de funcionários"
    return kpis, graficos, tabela


def _dashboard_marketing(df):
    df["data"] = _data(df["data"])
    df = df.dropna(subset=["data"])
    if df.empty:
        raise ErroPlanilha("Nenhuma data válida encontrada na coluna Data.")
    for campo in ["investimento", "cliques", "conversoes", "receita"]:
        df[campo] = _numero(df[campo]) if campo in df.columns else 0

    investimento = float(df["investimento"].sum())
    receita = float(df["receita"].sum())
    conversoes = int(df["conversoes"].sum())
    kpis = [
        _kpi("Investimento total", round(investimento, 2), "moeda"),
        _kpi("Cliques", int(df["cliques"].sum())),
        _kpi("Conversões", conversoes),
        _kpi("Custo por conversão",
             round(investimento / conversoes, 2) if conversoes else 0, "moeda"),
    ]
    if receita:
        kpis.append(_kpi("Receita gerada", round(receita, 2), "moeda"))
        kpis.append(_kpi("Retorno sobre investimento",
                         round(receita / investimento, 2) if investimento else 0,
                         "multiplo"))

    rotulos_i, valores_i = _por_mes(df["data"], df["investimento"])
    graficos = []
    if receita:
        rotulos_r, valores_r = _por_mes(df["data"], df["receita"])
        meses = sorted(set(rotulos_i) | set(rotulos_r),
                       key=lambda r: (int(r.split("/")[1]), MESES.index(r.split("/")[0])))
        mapa_i = dict(zip(rotulos_i, valores_i))
        mapa_r = dict(zip(rotulos_r, valores_r))
        graficos.append(_grafico("Investimento x receita por mês", "barra", meses,
                                 [("Investimento", [mapa_i.get(m, 0) for m in meses]),
                                  ("Receita", [mapa_r.get(m, 0) for m in meses])]))
    else:
        graficos.append(_grafico("Investimento por mês", "linha", rotulos_i,
                                 [("Investimento", valores_i)]))
    if "canal" in df.columns:
        rotulos, valores = _ranking(df["canal"].fillna("Não informado"),
                                    df["conversoes"])
        graficos.append(_grafico("Conversões por canal", "rosca", rotulos,
                                 [("Conversões", valores)]))
    rotulos, valores = _ranking(df["campanha"], df["investimento"])
    graficos.append(_grafico("Investimento por campanha", "barra", rotulos,
                             [("Investimento", valores)]))

    campanhas = (df.groupby("campanha")
                 .agg(investimento=("investimento", "sum"),
                      cliques=("cliques", "sum"),
                      conversoes=("conversoes", "sum"),
                      receita=("receita", "sum"))
                 .sort_values("investimento", ascending=False)
                 .head(10).reset_index())
    tabela = {"colunas": ["Campanha", "Investimento", "Cliques", "Conversões",
                          "Receita gerada"],
              "linhas": [[str(c), round(float(i), 2), int(cl), int(cv),
                          round(float(r), 2)]
                         for c, i, cl, cv, r in campanhas.itertuples(index=False)],
              "total_linhas": int(len(campanhas)), "titulo": "Campanhas"}
    return kpis, graficos, tabela


def _dashboard_atendimento(df):
    df["data"] = _data(df["data"])
    df = df.dropna(subset=["data"])
    if df.empty:
        raise ErroPlanilha("Nenhuma data válida encontrada na coluna Data.")
    status = df["status"].map(_normalizar_texto)
    resolvidos = status.isin(["resolvido", "concluido", "fechado", "finalizado",
                              "atendido"])
    if "tempo_resposta" in df.columns:
        tempos = _numero(df["tempo_resposta"])
        tempo_medio = round(float(tempos[tempos > 0].mean()), 2) if (tempos > 0).any() else 0
    else:
        tempo_medio = 0
    if "satisfacao" in df.columns:
        notas = _numero(df["satisfacao"])
        nota_media = round(float(notas[notas > 0].mean()), 2) if (notas > 0).any() else 0
    else:
        nota_media = 0

    kpis = [
        _kpi("Atendimentos", int(len(df))),
        _kpi("Resolvidos", int(resolvidos.sum())),
        _kpi("Taxa de resolução",
             round(float(resolvidos.mean()) * 100, 1), "percentual"),
        _kpi("Tempo médio de resposta (h)", tempo_medio),
    ]
    if nota_media:
        kpis.append(_kpi("Satisfação média", nota_media))

    rotulos, valores = _por_mes(df["data"], pd.Series(1, index=df.index))
    graficos = [_grafico("Atendimentos por mês", "linha", rotulos,
                         [("Atendimentos", valores)])]
    for campo, titulo, tipo in [("canal", "Atendimentos por canal", "rosca"),
                                ("assunto", "Atendimentos por assunto", "barra"),
                                ("atendente", "Atendimentos por atendente", "barra")]:
        if campo in df.columns:
            contagem = df[campo].fillna("Não informado").value_counts().head(8)
            graficos.append(_grafico(titulo, tipo,
                                     [str(i) for i in contagem.index],
                                     [("Atendimentos",
                                       [int(v) for v in contagem.values])]))

    tabela = _tabela(df.sort_values("data", ascending=False),
                     ["data", "cliente", "canal", "atendente", "assunto", "status"])
    tabela["titulo"] = "Atendimentos recentes"
    return kpis, graficos, tabela


_CALCULADORES = {
    "vendas": _dashboard_vendas,
    "contabilidade": _dashboard_contabilidade,
    "advocacia": _dashboard_advocacia,
    "financeiro": _dashboard_financeiro,
    "estoque": _dashboard_estoque,
    "rh": _dashboard_rh,
    "marketing": _dashboard_marketing,
    "atendimento": _dashboard_atendimento,
}


# ---------- Comparação de períodos ----------

def _rotulo_mes(periodo):
    return f"{MESES[periodo.month - 1]}/{str(periodo.year)[2:]}"


def _comparar_meses(datas, valores, rotulo, formato="moeda"):
    """Mês mais recente da planilha contra o mês anterior a ele.

    Devolve None quando não há data válida ou só existe um mês, porque
    comparar com um mês que não está na planilha inventaria número.
    """
    validos = datas.notna()
    if not validos.any():
        return None
    periodos = datas[validos].dt.to_period("M")
    valores = valores[validos]
    meses = sorted(periodos.unique())
    if len(meses) < 2:
        return None
    atual, anterior = meses[-1], meses[-2]
    # Só compara meses vizinhos: jan contra dez do ano anterior, nunca
    # um mês contra outro distante como se fossem seguidos.
    if anterior != atual - 1:
        return None
    valor_atual = round(float(valores[periodos == atual].sum()), 2)
    valor_anterior = round(float(valores[periodos == anterior].sum()), 2)
    if valor_anterior == 0:
        variacao = None
    else:
        variacao = round((valor_atual - valor_anterior) / abs(valor_anterior) * 100, 1)
    return {
        "rotulo": rotulo,
        "formato": formato,
        "periodo_atual": _rotulo_mes(atual),
        "periodo_anterior": _rotulo_mes(anterior),
        "valor_atual": valor_atual,
        "valor_anterior": valor_anterior,
        "variacao_percentual": variacao,
        "direcao": ("subiu" if valor_atual > valor_anterior
                    else "caiu" if valor_atual < valor_anterior else "igual"),
    }


def _comparacao_periodos(df, modelo_id):
    """Comparação mês atual x anterior da métrica principal do modelo."""
    try:
        if modelo_id == "vendas":
            return [_comparar_meses(df["data"], df["valor"], "Receita")]
        if modelo_id == "contabilidade":
            tipo = df["tipo"].map(_normalizar_texto)
            sinal = tipo.map(
                lambda t: 1 if t in ("receita", "entrada", "credito", "r") else -1)
            return [_comparar_meses(df["data"], df["valor"] * sinal, "Saldo")]
        if modelo_id == "financeiro":
            tipo = df["tipo"].map(_normalizar_texto)
            sinal = tipo.map(
                lambda t: 1 if t in ("receber", "a receber", "receita",
                                     "entrada", "credito") else -1)
            return [_comparar_meses(df["data"], df["valor"] * sinal,
                                    "Saldo de vencimentos")]
        if modelo_id == "marketing":
            comparacoes = [_comparar_meses(df["data"], df["investimento"],
                                           "Investimento")]
            if float(df["receita"].sum()):
                comparacoes.append(
                    _comparar_meses(df["data"], df["receita"], "Receita gerada"))
            return comparacoes
        if modelo_id == "atendimento":
            contagem = pd.Series(1, index=df.index)
            return [_comparar_meses(df["data"], contagem, "Atendimentos",
                                    formato="numero")]
        if modelo_id == "rh" and "data_admissao" in df.columns:
            contagem = pd.Series(1, index=df.index)
            return [_comparar_meses(df["data_admissao"], contagem, "Admissões",
                                    formato="numero")]
        if modelo_id == "advocacia" and "prazo" in df.columns:
            contagem = pd.Series(1, index=df.index)
            return [_comparar_meses(df["prazo"], contagem, "Prazos",
                                    formato="numero")]
    except (KeyError, TypeError, ValueError):
        return []
    return []


# ---------- Alertas automáticos ----------

def _alerta(nivel, titulo, descricao, itens=None):
    return {"nivel": nivel, "titulo": titulo, "descricao": descricao,
            "quantidade": len(itens) if itens is not None else 0,
            "itens": (itens or [])[:20]}


def _formatar_data(valor):
    return valor.strftime("%d/%m/%Y")


def _alertas_estoque(df):
    alertas = []
    zerados = df[df["quantidade"] <= 0]
    if not zerados.empty:
        alertas.append(_alerta(
            "critico", "Produtos zerados no estoque",
            "Estes itens estão sem nenhuma unidade. Reponha antes de vender.",
            [str(p) for p in zerados["produto"]]))
    abaixo = df[(df["quantidade"] > 0) &
                (df["quantidade"] < df["estoque_minimo"])]
    if not abaixo.empty:
        alertas.append(_alerta(
            "atencao", "Produtos abaixo do estoque mínimo",
            "Estes itens estão perto de acabar e precisam de reposição.",
            [f"{p} — {int(q)} un. (mínimo {int(m)})"
             for p, q, m in zip(abaixo["produto"], abaixo["quantidade"],
                                abaixo["estoque_minimo"])]))
    return alertas


def _alertas_financeiro(df, hoje):
    if "status" in df.columns:
        status = df["status"].map(_normalizar_texto)
        quitado = status.isin(["pago", "recebido", "quitado", "baixado", "sim"])
    else:
        quitado = pd.Series(False, index=df.index)
    abertos = df[~quitado]
    alertas = []
    vencidas = abertos[abertos["data"] < hoje].sort_values("data")
    if not vencidas.empty:
        total = float(vencidas["valor"].sum())
        alertas.append(_alerta(
            "critico", "Contas vencidas em aberto",
            f"{len(vencidas)} conta(s) passaram do vencimento, "
            f"somando R$ {total:,.2f}.".replace(",", "X").replace(".", ",")
            .replace("X", "."),
            [f"{d} — {_formatar_data(v)}"
             for d, v in zip(vencidas["descricao"], vencidas["data"])]))
    proximas = abertos[(abertos["data"] >= hoje) &
                       (abertos["data"] <= hoje + timedelta(days=7))
                       ].sort_values("data")
    if not proximas.empty:
        alertas.append(_alerta(
            "atencao", "Contas vencendo nos próximos 7 dias",
            "Prepare o caixa: estes vencimentos estão chegando.",
            [f"{d} — {_formatar_data(v)}"
             for d, v in zip(proximas["descricao"], proximas["data"])]))
    return alertas


def _alertas_advocacia(df, hoje):
    if "prazo" not in df.columns:
        return []
    status = df["status"].map(_normalizar_texto)
    ativos = ~status.isin(["encerrado", "concluido", "arquivado", "finalizado"])
    com_prazo = df[ativos & df["prazo"].notna()]
    alertas = []
    vencidos = com_prazo[com_prazo["prazo"] < hoje].sort_values("prazo")
    if not vencidos.empty:
        alertas.append(_alerta(
            "critico", "Prazos vencidos em processos ativos",
            "Estes prazos já passaram e o processo continua ativo.",
            [f"{p} ({c}) — {_formatar_data(v)}"
             for p, c, v in zip(vencidos["processo"], vencidos["cliente"],
                                vencidos["prazo"])]))
    proximos = com_prazo[(com_prazo["prazo"] >= hoje) &
                         (com_prazo["prazo"] <= hoje + timedelta(days=7))
                         ].sort_values("prazo")
    if not proximos.empty:
        alertas.append(_alerta(
            "atencao", "Prazos nos próximos 7 dias",
            "Estes processos têm prazo chegando nesta semana.",
            [f"{p} ({c}) — {_formatar_data(v)}"
             for p, c, v in zip(proximos["processo"], proximos["cliente"],
                                proximos["prazo"])]))
    return alertas


def _alertas_gerais(df, modelo_id, hoje):
    """Alertas de saúde do negócio a partir dos próprios indicadores."""
    alertas = []
    if modelo_id == "contabilidade":
        tipo = df["tipo"].map(_normalizar_texto)
        receitas = float(df.loc[tipo.isin(
            ["receita", "entrada", "credito", "r"]), "valor"].sum())
        despesas = float(df.loc[tipo.isin(
            ["despesa", "saida", "debito", "d"]), "valor"].sum())
        if despesas > receitas:
            alertas.append(_alerta(
                "atencao", "Despesas maiores que as receitas",
                "No período da planilha, saiu mais dinheiro do que entrou."))
    if modelo_id == "atendimento":
        status = df["status"].map(_normalizar_texto)
        resolvidos = status.isin(
            ["resolvido", "concluido", "fechado", "finalizado", "atendido"])
        if len(df) and float(resolvidos.mean()) < 0.7:
            alertas.append(_alerta(
                "atencao", "Taxa de resolução abaixo de 70%",
                "Muitos atendimentos continuam abertos no período."))
        if "satisfacao" in df.columns:
            notas = _numero(df["satisfacao"])
            validas = notas[notas > 0]
            if not validas.empty and float(validas.mean()) < 3.5:
                alertas.append(_alerta(
                    "atencao", "Satisfação média abaixo de 3,5",
                    "Os clientes avaliaram o atendimento abaixo do esperado."))
    if modelo_id == "marketing":
        investimento = float(df["investimento"].sum())
        conversoes = float(df["conversoes"].sum())
        if investimento > 0 and conversoes == 0:
            alertas.append(_alerta(
                "critico", "Investimento sem nenhuma conversão",
                "Houve gasto em campanhas e nenhum resultado registrado."))
    return alertas


def gerar_alertas(df, modelo_id, hoje=None):
    """Alertas do dashboard, do mais grave para o menos grave."""
    hoje = hoje if hoje is not None else pd.Timestamp.today().normalize()
    try:
        if modelo_id == "estoque":
            alertas = _alertas_estoque(df)
        elif modelo_id == "financeiro":
            alertas = _alertas_financeiro(df, hoje)
        elif modelo_id == "advocacia":
            alertas = _alertas_advocacia(df, hoje)
        else:
            alertas = []
        alertas += _alertas_gerais(df, modelo_id, hoje)
    except (KeyError, TypeError, ValueError):
        return []
    ordem = {"critico": 0, "atencao": 1, "info": 2}
    return sorted(alertas, key=lambda a: ordem.get(a["nivel"], 3))


def processar(conteudo, nome_arquivo, modelo_id):
    """Ponto de entrada: bytes da planilha -> dashboard em dicionário."""
    if modelo_id not in MODELOS:
        raise ErroPlanilha("Modelo de relatório não reconhecido.")
    df = ler_planilha(conteudo, nome_arquivo)
    df = mapear_colunas(df, modelo_id)
    # Qualidade sobre a planilha como veio, antes de o cálculo
    # descartar linhas com data inválida e esconder o problema.
    from decisoes import saude_financeira, simulador, validar_planilha
    qualidade = validar_planilha(df.copy(), modelo_id)
    kpis, graficos, tabela = _CALCULADORES[modelo_id](df)
    comparacoes = [c for c in _comparacao_periodos(df, modelo_id) if c]
    from analises import gerar_analises
    return {
        "modelo": modelo_id,
        "modelo_nome": MODELOS[modelo_id]["nome"],
        "linhas_processadas": int(len(df)),
        "kpis": kpis,
        "graficos": graficos,
        "tabela": tabela,
        "comparacao": comparacoes,
        "alertas": gerar_alertas(df, modelo_id),
        "analises": gerar_analises(df, modelo_id),
        "qualidade": qualidade,
        "saude": saude_financeira(df, modelo_id, qualidade),
        "simulador": simulador(df, modelo_id),
    }
