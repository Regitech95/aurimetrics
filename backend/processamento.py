"""Leitura da planilha e cálculo dos indicadores de cada modelo.

Este módulo não conhece HTTP: recebe os bytes do arquivo e devolve um
dicionário pronto para virar JSON. Assim dá para testar o cálculo sem
subir o servidor.
"""

import io
import unicodedata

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
                      (df["prazo"] <= hoje + pd.Timedelta(days=30)) & ativos]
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


_CALCULADORES = {
    "vendas": _dashboard_vendas,
    "contabilidade": _dashboard_contabilidade,
    "advocacia": _dashboard_advocacia,
}


def processar(conteudo, nome_arquivo, modelo_id):
    """Ponto de entrada: bytes da planilha -> dashboard em dicionário."""
    if modelo_id not in MODELOS:
        raise ErroPlanilha("Modelo de relatório não reconhecido.")
    df = ler_planilha(conteudo, nome_arquivo)
    df = mapear_colunas(df, modelo_id)
    kpis, graficos, tabela = _CALCULADORES[modelo_id](df)
    return {
        "modelo": modelo_id,
        "modelo_nome": MODELOS[modelo_id]["nome"],
        "linhas_processadas": int(len(df)),
        "kpis": kpis,
        "graficos": graficos,
        "tabela": tabela,
    }
