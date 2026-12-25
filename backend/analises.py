"""Análises de decisão a partir dos dados reais da planilha.

Cada análise devolve título, descrição e itens com valor — ou um
aviso honesto quando a planilha não tem a coluna necessária. Nenhum
número é inventado: sem custo não falamos de lucro, sem hora não
falamos de horário, e a previsão do próximo mês é apresentada como
estimativa, com a base usada.
"""

import pandas as pd

from processamento import MESES, _data, _normalizar_texto, _numero

DIAS_SEMANA = ["segunda-feira", "terça-feira", "quarta-feira",
               "quinta-feira", "sexta-feira", "sábado", "domingo"]


def _analise(titulo, descricao, itens=None, aviso=None):
    return {"titulo": titulo, "descricao": descricao,
            "itens": itens or [], "aviso": aviso}


def _item(rotulo, valor, formato="moeda", detalhe=""):
    return {"rotulo": str(rotulo), "valor": valor,
            "formato": formato, "detalhe": detalhe}


def _moeda_texto(valor):
    return (f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",")
            .replace("X", "."))


# ---------- 1. Produto mais lucrativo x produto parado ----------

def _produto_lucrativo_parado_vendas(df):
    agrupado = df.groupby("produto").agg(
        receita=("valor", "sum"), quantidade=("quantidade", "sum"),
        ultima=("data", "max"))
    itens = []
    if "custo" in df.columns:
        lucro = (df["valor"] - _numero(df["custo"])).groupby(
            df["produto"]).sum().sort_values(ascending=False)
        margem = (lucro / agrupado["receita"].replace(0, pd.NA) * 100)
        melhor = lucro.index[0]
        itens.append(_item(
            f"Mais lucrativo: {melhor}", round(float(lucro.iloc[0]), 2),
            detalhe=f"receita {_moeda_texto(float(agrupado.loc[melhor, 'receita']))}"
                    f" · margem {float(margem[melhor]):.1f}%".replace(".", ",")
                    if pd.notna(margem[melhor]) else ""))
        if len(lucro) > 1:
            pior = lucro.index[-1]
            itens.append(_item(
                f"Menor lucro: {pior}", round(float(lucro.iloc[-1]), 2),
                detalhe="prejuízo no período" if lucro.iloc[-1] < 0 else ""))
        aviso = None
    else:
        aviso = ("Sem a coluna Custo total não dá para falar de lucro; "
                 "abaixo vai o ranking por receita. Adicione o custo de "
                 "cada venda para ver o produto mais lucrativo.")
        melhor = agrupado["receita"].idxmax()
        itens.append(_item(f"Maior receita: {melhor}",
                           round(float(agrupado.loc[melhor, "receita"]), 2)))
    parado = agrupado.sort_values(["quantidade", "receita"]).index[0]
    ultima = agrupado.loc[parado, "ultima"]
    itens.append(_item(
        f"Mais parado: {parado}",
        int(agrupado.loc[parado, "quantidade"]), formato="numero",
        detalhe=f"unidade(s) vendida(s) · receita "
                f"{_moeda_texto(float(agrupado.loc[parado, 'receita']))} · "
                f"última venda em {ultima.strftime('%d/%m/%Y')}"))
    return _analise(
        "Produto mais lucrativo x produto parado",
        "Onde o dinheiro entra de verdade e o que está girando pouco.",
        itens, aviso)


def _produto_parado_estoque(df):
    itens = []
    if "preco" in df.columns and float(df["custo"].sum()) > 0:
        margem_potencial = (( _numero(df["preco"]) - df["custo"])
                            * df["quantidade"])
        indice = margem_potencial.idxmax()
        itens.append(_item(
            f"Maior margem potencial: {df.loc[indice, 'produto']}",
            round(float(margem_potencial.loc[indice]), 2),
            detalhe="se vender todo o estoque pelo preço atual"))
    indice_parado = df["valor_estoque"].idxmax()
    detalhe = (f"{int(df.loc[indice_parado, 'quantidade'])} un. paradas")
    if "ultima_venda" in df.columns:
        ultima = _data(df["ultima_venda"]).loc[indice_parado]
        if pd.notna(ultima):
            detalhe += f" · última venda em {ultima.strftime('%d/%m/%Y')}"
    itens.append(_item(
        f"Maior valor parado: {df.loc[indice_parado, 'produto']}",
        round(float(df.loc[indice_parado, "valor_estoque"]), 2),
        detalhe=detalhe))
    aviso = None
    if "preco" not in df.columns:
        aviso = ("Sem a coluna Preço de venda não dá para estimar a "
                 "margem; mostramos o maior valor parado em estoque.")
    return _analise(
        "Produto mais lucrativo x produto parado",
        "Margem potencial do estoque e onde o dinheiro está parado.",
        itens, aviso)


# ---------- 2. Clientes que mais atrasam pagamento ----------

def _clientes_que_atrasam(df, hoje):
    tipo = df["tipo"].map(_normalizar_texto)
    receber = df[tipo.isin(["receber", "a receber", "receita",
                            "entrada", "credito"])].copy()
    if receber.empty:
        return _analise("Clientes que mais atrasam pagamento",
                        "Contas a receber vencidas, por cliente.",
                        aviso="A planilha não tem contas a receber.")
    nome = "cliente" if "cliente" in df.columns else "descricao"
    aviso = None
    if nome == "descricao":
        aviso = ("Sem a coluna Cliente, agrupamos pela descrição da "
                 "conta. Adicione o cliente para ver o atraso por pessoa.")
    if "status" in df.columns:
        status = receber["status"].map(_normalizar_texto)
        quitado = status.isin(["pago", "recebido", "quitado", "baixado", "sim"])
    else:
        quitado = pd.Series(False, index=receber.index)
    itens = []
    vencidos = receber[(~quitado) & (receber["data"] < hoje)].copy()
    if not vencidos.empty:
        vencidos["dias_atraso"] = (hoje - vencidos["data"]).dt.days
        por_cliente = vencidos.groupby(nome).agg(
            total=("valor", "sum"), contas=("valor", "count"),
            maior_atraso=("dias_atraso", "max")).sort_values(
                "total", ascending=False).head(5)
        for cliente, linha in por_cliente.iterrows():
            itens.append(_item(
                cliente, round(float(linha["total"]), 2),
                detalhe=f"{int(linha['contas'])} conta(s) vencida(s) · "
                        f"maior atraso de {int(linha['maior_atraso'])} dia(s)"))
    if "data_pagamento" in df.columns:
        pagos = receber.copy()
        pagos["pagamento"] = _data(pagos["data_pagamento"])
        atrasados = pagos[pagos["pagamento"].notna()
                          & (pagos["pagamento"] > pagos["data"])].copy()
        if not atrasados.empty:
            atrasados["dias"] = (atrasados["pagamento"]
                                 - atrasados["data"]).dt.days
            media = atrasados.groupby(nome)["dias"].mean().sort_values(
                ascending=False).head(3)
            for cliente, dias in media.items():
                itens.append(_item(
                    f"{cliente} (já pago, com atraso)",
                    round(float(dias), 1), formato="numero",
                    detalhe="dias de atraso em média nos pagamentos feitos"))
    if not itens:
        return _analise("Clientes que mais atrasam pagamento",
                        "Contas a receber vencidas, por cliente.",
                        aviso="Nenhuma conta a receber vencida na planilha. "
                              "Bom sinal!")
    return _analise("Clientes que mais atrasam pagamento",
                    "Quem está segurando o seu caixa, do maior valor "
                    "vencido para o menor.", itens, aviso)


# ---------- 3. Dia e horário de maior venda ----------

def _dia_horario_maior_venda(df):
    por_dia = df.groupby(df["data"].dt.weekday).agg(
        receita=("valor", "sum"), vendas=("valor", "count"))
    melhor_dia = int(por_dia["receita"].idxmax())
    itens = [_item(f"Melhor dia: {DIAS_SEMANA[melhor_dia]}",
                   round(float(por_dia.loc[melhor_dia, "receita"]), 2),
                   detalhe=f"{int(por_dia.loc[melhor_dia, 'vendas'])} "
                           f"venda(s) no período")]
    pior_dia = int(por_dia["receita"].idxmin())
    if pior_dia != melhor_dia:
        itens.append(_item(f"Dia mais fraco: {DIAS_SEMANA[pior_dia]}",
                           round(float(por_dia.loc[pior_dia, "receita"]), 2)))
    horas = None
    if "hora" in df.columns:
        texto = df["hora"].astype(str).str.extract(r"(\d{1,2})")[0]
        horas = pd.to_numeric(texto, errors="coerce")
    elif (df["data"].dt.hour != 0).any():
        horas = df["data"].dt.hour
    aviso = None
    if horas is not None and horas.notna().any():
        por_hora = df.groupby(horas)["valor"].sum()
        melhor_hora = int(por_hora.idxmax())
        itens.append(_item(f"Horário de pico: {melhor_hora}h",
                           round(float(por_hora.max()), 2),
                           detalhe="receita somada nesse horário"))
    else:
        aviso = ("A planilha não traz o horário das vendas; adicione a "
                 "coluna Hora para ver o horário de pico.")
    return _analise("Dia e horário de maior venda",
                    "Quando a loja vende mais, para reforçar equipe e "
                    "campanhas.", itens, aviso)


# ---------- 4. Despesas que mais cresceram (vazamento) ----------

def _despesas_que_cresceram(df, modelo_id):
    tipo = df["tipo"].map(_normalizar_texto)
    if modelo_id == "contabilidade":
        despesas = df[tipo.isin(["despesa", "saida", "debito", "d"])]
    else:
        despesas = df[tipo.isin(["pagar", "a pagar", "despesa",
                                 "saida", "debito"])]
    titulo = "Despesas que mais cresceram (vazamento)"
    if despesas.empty:
        return _analise(titulo, "Comparação das despesas entre os dois "
                                "meses mais recentes.",
                        aviso="A planilha não tem despesas.")
    periodos = despesas["data"].dt.to_period("M")
    meses = sorted(periodos.dropna().unique())
    if len(meses) < 2 or meses[-2] != meses[-1] - 1:
        return _analise(
            titulo, "Comparação das despesas entre os dois meses mais "
                    "recentes.",
            aviso="Precisa de despesas em pelo menos dois meses seguidos "
                  "para comparar o crescimento.")
    atual, anterior = meses[-1], meses[-2]
    campo = "categoria" if "categoria" in df.columns else "descricao"
    aviso = None
    if campo == "descricao":
        aviso = ("Sem a coluna Categoria, comparamos pela descrição de "
                 "cada despesa.")
    soma_atual = despesas[periodos == atual].groupby(campo)["valor"].sum()
    soma_anterior = despesas[periodos == anterior].groupby(campo)["valor"].sum()
    comparacao = pd.DataFrame({"atual": soma_atual,
                               "anterior": soma_anterior}).fillna(0)
    comparacao["crescimento"] = comparacao["atual"] - comparacao["anterior"]
    cresceram = comparacao[comparacao["crescimento"] > 0].sort_values(
        "crescimento", ascending=False).head(5)
    rotulo_atual = f"{MESES[atual.month - 1]}/{str(atual.year)[2:]}"
    rotulo_anterior = f"{MESES[anterior.month - 1]}/{str(anterior.year)[2:]}"
    if cresceram.empty:
        return _analise(
            titulo, f"De {rotulo_anterior} para {rotulo_atual}, nenhuma "
                    f"despesa cresceu.", aviso="Bom sinal: sem vazamento "
                    "novo no último mês.")
    itens = []
    for nome, linha in cresceram.iterrows():
        percentual = (linha["crescimento"] / linha["anterior"] * 100
                      if linha["anterior"] else None)
        detalhe = (f"de {_moeda_texto(float(linha['anterior']))} para "
                   f"{_moeda_texto(float(linha['atual']))}")
        if percentual is not None:
            detalhe += f" · +{percentual:.1f}%".replace(".", ",")
        else:
            detalhe += " · despesa nova no mês"
        itens.append(_item(nome, round(float(linha["crescimento"]), 2),
                           detalhe=detalhe))
    return _analise(titulo,
                    f"O que mais aumentou de {rotulo_anterior} para "
                    f"{rotulo_atual}.", itens, aviso)


# ---------- 5. Prazos e vencimentos da semana ----------

def _prazos_da_semana(df, modelo_id, hoje):
    titulo = "Prazos e vencimentos da semana"
    fim = hoje + pd.Timedelta(days=7)
    if modelo_id == "advocacia":
        if "prazo" not in df.columns:
            return _analise(titulo, "Processos com prazo nos próximos "
                                    "7 dias.",
                            aviso="A planilha não tem a coluna Prazo.")
        status = df["status"].map(_normalizar_texto)
        ativos = ~status.isin(["encerrado", "concluido", "arquivado",
                               "finalizado"])
        semana = df[ativos & df["prazo"].notna()
                    & (df["prazo"] >= hoje) & (df["prazo"] <= fim)
                    ].sort_values("prazo")
        vencidos = df[ativos & df["prazo"].notna()
                      & (df["prazo"] < hoje)]
        itens = [_item(f"{p} ({c})", v.strftime("%d/%m/%Y"),
                       formato="texto",
                       detalhe=DIAS_SEMANA[v.weekday()])
                 for p, c, v in zip(semana["processo"], semana["cliente"],
                                    semana["prazo"])]
        descricao = f"{len(semana)} prazo(s) nos próximos 7 dias."
        if len(vencidos):
            descricao += (f" Atenção: {len(vencidos)} prazo(s) já "
                          f"vencido(s) em processos ativos.")
        return _analise(titulo, descricao, itens,
                        None if itens else
                        "Nenhum prazo nos próximos 7 dias.")
    # Contabilidade e financeiro: vencimentos da semana.
    tipo = df["tipo"].map(_normalizar_texto)
    if modelo_id == "contabilidade":
        contas = df[tipo.isin(["despesa", "saida", "debito", "d"])]
        rotulo_tipo = "despesas"
    else:
        contas = df
        rotulo_tipo = "contas"
    if "status" in df.columns:
        status = contas["status"].map(_normalizar_texto)
        contas = contas[~status.isin(
            ["pago", "recebido", "quitado", "baixado", "sim"])]
    semana = contas[(contas["data"] >= hoje)
                    & (contas["data"] <= fim)].sort_values("data")
    itens = [_item(d, round(float(v), 2),
                   detalhe=f"vence em {data.strftime('%d/%m/%Y')} "
                           f"({DIAS_SEMANA[data.weekday()]})")
             for d, v, data in zip(semana["descricao"], semana["valor"],
                                   semana["data"])]
    total = float(semana["valor"].sum())
    descricao = (f"{len(semana)} {rotulo_tipo} vencendo nos próximos "
                 f"7 dias, somando {_moeda_texto(total)}.")
    return _analise(titulo, descricao, itens,
                    None if itens else
                    "Nenhum vencimento nos próximos 7 dias.")


# ---------- 6. Previsão simples do próximo mês ----------

def _serie_mensal(df, modelo_id):
    """(datas, valores, rótulo, formato) da métrica principal."""
    if modelo_id == "vendas":
        return df["data"], df["valor"], "Receita", "moeda"
    if modelo_id == "contabilidade":
        tipo = df["tipo"].map(_normalizar_texto)
        sinal = tipo.map(lambda t: 1 if t in ("receita", "entrada",
                                              "credito", "r") else -1)
        return df["data"], df["valor"] * sinal, "Saldo", "moeda"
    if modelo_id == "financeiro":
        tipo = df["tipo"].map(_normalizar_texto)
        sinal = tipo.map(lambda t: 1 if t in ("receber", "a receber",
                                              "receita", "entrada",
                                              "credito") else -1)
        return df["data"], df["valor"] * sinal, "Saldo de vencimentos", "moeda"
    if modelo_id == "marketing":
        if "receita" in df.columns and float(df["receita"].sum()):
            return df["data"], df["receita"], "Receita gerada", "moeda"
        return df["data"], df["investimento"], "Investimento", "moeda"
    if modelo_id == "atendimento":
        return (df["data"], pd.Series(1, index=df.index),
                "Atendimentos", "numero")
    return None


def _previsao_proximo_mes(df, modelo_id):
    titulo = "Previsão do próximo mês (estimativa)"
    serie = _serie_mensal(df, modelo_id)
    if serie is None:
        return _analise(titulo, "Estimativa a partir dos meses da planilha.",
                        aviso="Este modelo não tem série mensal para prever.")
    datas, valores, rotulo, formato = serie
    validos = datas.notna()
    mensal = valores[validos].groupby(
        datas[validos].dt.to_period("M")).sum().sort_index()
    if len(mensal) < 3:
        return _analise(
            titulo, "Estimativa a partir dos meses da planilha.",
            aviso=f"Precisa de pelo menos 3 meses de dados para estimar; "
                  f"a planilha tem {len(mensal)}.")
    ultimos = mensal.tail(3)
    media = float(ultimos.mean())
    # Tendência simples: variação média mês a mês dos últimos 3 meses.
    tendencia = float(ultimos.diff().dropna().mean()) if len(ultimos) > 1 else 0.0
    estimativa = media + tendencia
    proximo = mensal.index[-1] + 1
    rotulo_proximo = f"{MESES[proximo.month - 1]}/{str(proximo.year)[2:]}"
    base = ", ".join(
        f"{MESES[p.month - 1]}/{str(p.year)[2:]}" for p in ultimos.index)
    itens = [_item(f"{rotulo} em {rotulo_proximo} (estimativa)",
                   round(estimativa, 2), formato=formato,
                   detalhe=f"média dos últimos 3 meses ({base}) "
                           f"ajustada pela tendência recente")]
    return _analise(
        titulo,
        "É uma estimativa simples a partir do histórico da planilha — "
        "serve para planejar, não é garantia de resultado.", itens)


def gerar_analises(df, modelo_id, hoje=None):
    """Análises de decisão do modelo, só com dados da planilha."""
    hoje = hoje if hoje is not None else pd.Timestamp.today().normalize()
    # Normaliza aqui também: o dashboard pode ter trabalhado numa cópia
    # filtrada do DataFrame, e a análise precisa das colunas prontas.
    df = df.copy()
    for coluna in ("data", "prazo", "data_pagamento", "ultima_venda",
                   "data_admissao"):
        if coluna in df.columns:
            df[coluna] = _data(df[coluna])
    for coluna in ("valor", "custo", "preco", "quantidade",
                   "investimento", "receita", "honorarios"):
        if coluna in df.columns:
            df[coluna] = _numero(df[coluna])
    if modelo_id == "vendas" and "quantidade" not in df.columns:
        df["quantidade"] = 1
    if modelo_id == "estoque":
        if "custo" not in df.columns:
            df["custo"] = 0
        df["valor_estoque"] = df["quantidade"] * df["custo"]
    analises = []

    def seguro(funcao, *args):
        try:
            analises.append(funcao(*args))
        except (KeyError, TypeError, ValueError, IndexError):
            pass

    if modelo_id == "vendas":
        seguro(_produto_lucrativo_parado_vendas, df)
        seguro(_dia_horario_maior_venda, df)
    elif modelo_id == "estoque":
        seguro(_produto_parado_estoque, df)
    elif modelo_id == "financeiro":
        seguro(_clientes_que_atrasam, df, hoje)
        seguro(_despesas_que_cresceram, df, modelo_id)
        seguro(_prazos_da_semana, df, modelo_id, hoje)
    elif modelo_id == "contabilidade":
        seguro(_despesas_que_cresceram, df, modelo_id)
        seguro(_prazos_da_semana, df, modelo_id, hoje)
    elif modelo_id == "advocacia":
        seguro(_prazos_da_semana, df, modelo_id, hoje)
    seguro(_previsao_proximo_mes, df, modelo_id)
    # Leva generalizada, para todo tipo de empresa.
    seguro(_ranking_equipe, df, modelo_id)
    seguro(_clientes_inativos, df, modelo_id)
    seguro(_acabando_x_encalhados, df, modelo_id)
    seguro(_ticket_por_canal, df, modelo_id)
    seguro(_sazonalidade, df, modelo_id)
    seguro(_resumo_semana, df, modelo_id, hoje)
    seguro(_comparar_com_passado, df, modelo_id)
    return analises


# ---------- Leva generalizada: serve para todo tipo de empresa ----------
# Cada análise usa as colunas que a planilha tiver; quando falta a
# coluna, devolve aviso honesto em vez de inventar número.

def _ranking_equipe(df, modelo_id):
    titulo = "Ranking de vendedores/equipe"
    if modelo_id == "vendas":
        if "vendedor" not in df.columns:
            return _analise(titulo, "Quem mais vende, em receita e ticket.",
                            aviso="A planilha não tem a coluna Vendedor.")
        grupo = df.groupby("vendedor").agg(
            receita=("valor", "sum"), vendas=("valor", "count"))
        grupo["ticket"] = grupo["receita"] / grupo["vendas"]
        grupo = grupo.sort_values("receita", ascending=False).head(5)
        itens = [_item(nome, round(float(linha["receita"]), 2),
                       detalhe=f"{int(linha['vendas'])} venda(s) · ticket "
                               f"médio {_moeda_texto(float(linha['ticket']))}")
                 for nome, linha in grupo.iterrows()]
        return _analise(titulo, "Quem mais vende, em receita e ticket médio.",
                        itens)
    if modelo_id == "atendimento":
        if "atendente" not in df.columns:
            return _analise(titulo, "Quem mais resolve atendimentos.",
                            aviso="A planilha não tem a coluna Atendente.")
        status = df["status"].map(_normalizar_texto)
        resolvido = status.isin(["resolvido", "concluido", "fechado",
                                 "finalizado", "atendido"])
        grupo = df.groupby("atendente").agg(total=("status", "count"))
        grupo["resolvidos"] = resolvido.groupby(df["atendente"]).sum()
        grupo = grupo.sort_values("resolvidos", ascending=False).head(5)
        itens = [_item(nome, int(linha["resolvidos"]), formato="numero",
                       detalhe=f"de {int(linha['total'])} atendimento(s)")
                 for nome, linha in grupo.iterrows()]
        return _analise(titulo, "Quem mais resolve atendimentos.", itens)
    if modelo_id == "marketing":
        grupo = df.groupby("campanha").agg(
            investimento=("investimento", "sum"))
        if "conversoes" in df.columns:
            grupo["conversoes"] = _numero(df["conversoes"]).groupby(
                df["campanha"]).sum()
        grupo = grupo.sort_values("investimento", ascending=False).head(5)
        itens = []
        for nome, linha in grupo.iterrows():
            detalhe = ""
            if "conversoes" in grupo.columns:
                detalhe = f"{int(linha['conversoes'])} conversão(ões)"
            itens.append(_item(nome, round(float(linha["investimento"]), 2),
                               detalhe=detalhe))
        return _analise(titulo, "Campanhas que mais receberam investimento.",
                        itens)
    if modelo_id == "rh" and "departamento" in df.columns:
        grupo = df.groupby("departamento").agg(
            folha=("salario", "sum"), pessoas=("salario", "count")
        ).sort_values("folha", ascending=False).head(5)
        itens = [_item(nome, round(float(linha["folha"]), 2),
                       detalhe=f"{int(linha['pessoas'])} pessoa(s) · folha "
                               f"mensal do departamento")
                 for nome, linha in grupo.iterrows()]
        return _analise(titulo, "Departamentos por folha salarial.", itens)
    return _analise(titulo, "Ranking da equipe a partir da planilha.",
                    aviso="Este modelo não traz coluna de equipe para "
                          "ranquear (vendedor, atendente ou departamento).")


def _clientes_inativos(df, modelo_id):
    titulo = "Clientes inativos que sumiram"
    campo_data = "data"
    if modelo_id not in ("vendas", "atendimento") or "cliente" not in df.columns:
        return _analise(
            titulo, "Clientes sem compra/atendimento há mais de 60 dias.",
            aviso="Precisa da coluna Cliente com datas de compra ou "
                  "atendimento para identificar quem sumiu.")
    validos = df[df[campo_data].notna() & df["cliente"].notna()]
    if validos.empty:
        return _analise(titulo, "Clientes sem compra/atendimento há mais "
                                "de 60 dias.",
                        aviso="Sem datas ou clientes válidos na planilha.")
    referencia = validos[campo_data].max()
    ultimas = validos.groupby("cliente")[campo_data].max().sort_values()
    inativos = ultimas[ultimas <= referencia - pd.Timedelta(days=60)]
    if inativos.empty:
        return _analise(
            titulo, "Clientes sem compra/atendimento há mais de 60 dias.",
            aviso="Nenhum cliente sumido: todos apareceram nos últimos "
                  "60 dias da planilha.")
    itens = []
    for cliente, ultima in inativos.head(8).items():
        dias = int((referencia - ultima).days)
        total = ""
        if modelo_id == "vendas":
            soma = float(validos.loc[validos["cliente"] == cliente,
                                     "valor"].sum())
            total = f" · já comprou {_moeda_texto(soma)} no período"
        itens.append(_item(cliente, dias, formato="numero",
                           detalhe=f"dia(s) sem aparecer · última vez em "
                                   f"{ultima.strftime('%d/%m/%Y')}{total}"))
    return _analise(titulo,
                    "Quem não aparece há mais de 60 dias (contando da "
                    "data mais recente da planilha). Vale um contato "
                    "para trazer de volta.", itens)


def _acabando_x_encalhados(df, modelo_id):
    titulo = "Itens acabando x encalhados"
    if modelo_id == "estoque":
        itens = []
        minimo = (_numero(df["estoque_minimo"])
                  if "estoque_minimo" in df.columns
                  else pd.Series(0, index=df.index))
        acabando = df[df["quantidade"] <= minimo].sort_values("quantidade")
        for _, linha in acabando.head(5).iterrows():
            itens.append(_item(
                f"Acabando: {linha['produto']}",
                int(linha["quantidade"]), formato="numero",
                detalhe="unidade(s) em estoque"
                        + (" · zerado" if linha["quantidade"] <= 0 else "")))
        # Encalhado é o que tem estoque sobrando parado, não o que
        # está acabando.
        encalhados = df[df["quantidade"] > minimo].sort_values(
            "valor_estoque", ascending=False).head(3)
        for _, linha in encalhados.iterrows():
            if float(linha["valor_estoque"]) <= 0:
                continue
            detalhe = f"{int(linha['quantidade'])} un. paradas"
            if "ultima_venda" in df.columns:
                ultima = _data(df["ultima_venda"]).loc[linha.name]
                if pd.notna(ultima):
                    detalhe += f" · última venda em {ultima.strftime('%d/%m/%Y')}"
            itens.append(_item(f"Encalhado: {linha['produto']}",
                               round(float(linha["valor_estoque"]), 2),
                               detalhe=detalhe))
        return _analise(titulo,
                        "O que precisa repor já e onde o dinheiro está "
                        "parado.", itens)
    if modelo_id == "vendas":
        grupo = df.groupby("produto").agg(
            quantidade=("quantidade", "sum"), receita=("valor", "sum"),
            ultima=("data", "max"))
        giro = grupo.sort_values("quantidade", ascending=False)
        itens = [_item(f"Maior giro: {giro.index[0]}",
                       int(giro.iloc[0]["quantidade"]), formato="numero",
                       detalhe="unidade(s) vendida(s) no período")]
        parado = grupo.sort_values(["quantidade", "ultima"]).iloc[0]
        itens.append(_item(
            f"Menor giro: {parado.name}", int(parado["quantidade"]),
            formato="numero",
            detalhe=f"unidade(s) · última venda em "
                    f"{parado['ultima'].strftime('%d/%m/%Y')}"))
        return _analise(titulo,
                        "Pelo giro de vendas: o que sai rápido e o que "
                        "quase não se mexe. Com a planilha de estoque, "
                        "esta análise mostra também o valor parado.",
                        itens)
    return _analise(titulo, "Itens acabando e encalhados.",
                    aviso="Esta análise usa as planilhas de estoque ou "
                          "de vendas.")


def _ticket_por_canal(df, modelo_id):
    titulo = "Ticket médio por canal"
    if modelo_id == "vendas":
        campo = "canal" if "canal" in df.columns else (
            "regiao" if "regiao" in df.columns else None)
        if campo is None:
            return _analise(titulo, "Valor médio de cada venda por canal.",
                            aviso="A planilha não tem coluna Canal (nem "
                                  "Região) para separar as vendas.")
        grupo = df.groupby(campo).agg(receita=("valor", "sum"),
                                      vendas=("valor", "count"))
        grupo["ticket"] = grupo["receita"] / grupo["vendas"]
        grupo = grupo.sort_values("ticket", ascending=False)
        itens = [_item(nome, round(float(linha["ticket"]), 2),
                       detalhe=f"{int(linha['vendas'])} venda(s) · receita "
                               f"{_moeda_texto(float(linha['receita']))}")
                 for nome, linha in grupo.iterrows()]
        aviso = ("Sem a coluna Canal, separamos por Região."
                 if campo == "regiao" else None)
        return _analise(titulo, "Valor médio de cada venda por canal.",
                        itens, aviso)
    if modelo_id == "marketing" and "canal" in df.columns:
        grupo = df.groupby("canal").agg(
            investimento=("investimento", "sum"))
        if "conversoes" in df.columns:
            grupo["conversoes"] = _numero(df["conversoes"]).groupby(
                df["canal"]).sum()
            grupo["custo_conversao"] = (
                grupo["investimento"] / grupo["conversoes"].replace(0, pd.NA))
            grupo = grupo.sort_values("custo_conversao")
            itens = [_item(
                nome,
                round(float(linha["custo_conversao"]), 2)
                if pd.notna(linha["custo_conversao"]) else 0,
                detalhe=f"custo por conversão · investiu "
                        f"{_moeda_texto(float(linha['investimento']))} · "
                        f"{int(linha['conversoes'])} conversão(ões)")
                for nome, linha in grupo.iterrows()]
            return _analise(titulo, "Custo por conversão em cada canal "
                                    "(menor é melhor).", itens)
        itens = [_item(nome, round(float(linha["investimento"]), 2),
                       detalhe="investimento no canal")
                 for nome, linha in grupo.iterrows()]
        return _analise(titulo, "Investimento por canal.", itens,
                        "Sem a coluna Conversões não dá para calcular o "
                        "custo por resultado.")
    if modelo_id == "atendimento" and "canal" in df.columns:
        grupo = df.groupby("canal").size().sort_values(ascending=False)
        itens = [_item(nome, int(total), formato="numero",
                       detalhe="atendimento(s) no período")
                 for nome, total in grupo.items()]
        return _analise(titulo, "Atendimentos por canal.", itens)
    return _analise(titulo, "Ticket médio por canal.",
                    aviso="A planilha não tem coluna Canal para separar "
                          "os resultados.")


def _sazonalidade(df, modelo_id):
    titulo = "Sazonalidade por mês"
    serie = _serie_mensal(df, modelo_id)
    if serie is None:
        return _analise(titulo, "Meses fortes e fracos do ano.",
                        aviso="Este modelo não tem série mensal.")
    datas, valores, rotulo, formato = serie
    validos = datas.notna()
    mensal = valores[validos].groupby(
        datas[validos].dt.to_period("M")).sum().sort_index()
    if len(mensal) < 3:
        return _analise(titulo, "Meses fortes e fracos do ano.",
                        aviso=f"Precisa de pelo menos 3 meses para ver "
                              f"sazonalidade; a planilha tem {len(mensal)}.")
    media = float(mensal.mean())
    melhor, pior = mensal.idxmax(), mensal.idxmin()
    def rotulo_mes(periodo):
        return f"{MESES[periodo.month - 1]}/{str(periodo.year)[2:]}"
    itens = [
        _item(f"Mês mais forte: {rotulo_mes(melhor)}",
              round(float(mensal.max()), 2), formato=formato,
              detalhe=f"{rotulo} do mês"),
        _item(f"Mês mais fraco: {rotulo_mes(pior)}",
              round(float(mensal.min()), 2), formato=formato,
              detalhe=f"{rotulo} do mês"),
        _item("Média mensal", round(media, 2), formato=formato,
              detalhe=f"em {len(mensal)} meses da planilha"),
    ]
    return _analise(titulo,
                    "Meses fortes e fracos para planejar estoque, equipe "
                    "e campanhas.", itens)


def _resumo_semana(df, modelo_id, hoje):
    titulo = "Resumo da semana"
    serie = _serie_mensal(df, modelo_id)
    if serie is None or "data" not in df.columns:
        return _analise(titulo, "A semana em linguagem simples.",
                        aviso="Este modelo não tem datas para resumir a "
                              "semana.")
    datas, valores, rotulo, formato = serie
    validos = datas.notna()
    if not validos.any():
        return _analise(titulo, "A semana em linguagem simples.",
                        aviso="Sem datas válidas na planilha.")
    referencia = min(hoje, datas[validos].max())
    semana = validos & (datas > referencia - pd.Timedelta(days=7)) \
        & (datas <= referencia)
    anterior = validos & (datas > referencia - pd.Timedelta(days=14)) \
        & (datas <= referencia - pd.Timedelta(days=7))
    total_semana = float(valores[semana].sum())
    total_anterior = float(valores[anterior].sum())
    registros = int(semana.sum())
    if formato == "moeda":
        texto_valor = _moeda_texto(total_semana)
    else:
        texto_valor = f"{total_semana:,.0f}".replace(",", ".")
    frases = [f"Nos últimos 7 dias da planilha, {rotulo.lower()} somou "
              f"{texto_valor} em {registros} registro(s)."]
    if total_anterior:
        variacao = (total_semana - total_anterior) / abs(total_anterior) * 100
        direcao = "a mais" if variacao > 0 else "a menos" if variacao < 0 \
            else "igual"
        frases.append(
            f"Isso é {abs(variacao):.1f}% {direcao} que a semana "
            f"anterior.".replace(".", ","))
    itens = [_item(" ".join(frases), round(total_semana, 2),
                   formato=formato,
                   detalhe=f"semana até {referencia.strftime('%d/%m/%Y')}")]
    return _analise(titulo, "A semana em linguagem simples, só com os "
                            "números reais da planilha.", itens)


def _comparar_com_passado(df, modelo_id):
    """Melhor e pior mês da planilha e o que mudou entre eles."""
    titulo = "Comparar com o próprio passado"
    serie = _serie_mensal(df, modelo_id)
    if serie is None:
        return _analise(titulo, "Melhor mês, pior mês e o que mudou.",
                        aviso="Este modelo não tem série mensal para "
                              "comparar com o passado.")
    datas, valores, rotulo, formato = serie
    validos = datas.notna()
    mensal = valores[validos].groupby(
        datas[validos].dt.to_period("M")).sum().sort_index()
    if len(mensal) < 2:
        return _analise(titulo, "Melhor mês, pior mês e o que mudou.",
                        aviso="Precisa de pelo menos 2 meses de dados; "
                              f"a planilha tem {len(mensal)}.")

    def rotulo_mes(periodo):
        return f"{MESES[periodo.month - 1]}/{str(periodo.year)[2:]}"

    melhor, pior = mensal.idxmax(), mensal.idxmin()
    valor_melhor, valor_pior = float(mensal.max()), float(mensal.min())
    itens = [
        _item(f"Melhor mês: {rotulo_mes(melhor)}", round(valor_melhor, 2),
              formato=formato, detalhe=f"{rotulo} do mês"),
        _item(f"Pior mês: {rotulo_mes(pior)}", round(valor_pior, 2),
              formato=formato, detalhe=f"{rotulo} do mês"),
    ]
    diferenca = valor_melhor - valor_pior
    detalhe_diferenca = f"{rotulo} a mais no melhor mês"
    if valor_pior:
        detalhe_diferenca += (f" · {diferenca / abs(valor_pior) * 100:.1f}% "
                              "acima do pior mês").replace(".", ",")
    itens.append(_item("Diferença entre os dois", round(diferenca, 2),
                       formato=formato, detalhe=detalhe_diferenca))

    # O que mudou: compara o agrupamento principal (categoria, produto,
    # canal...) entre o melhor e o pior mês, quando a planilha tem.
    periodos = datas.dt.to_period("M")
    for campo, nome_campo in (("categoria", "categoria"),
                              ("produto", "produto"),
                              ("canal", "canal"),
                              ("campanha", "campanha"),
                              ("vendedor", "vendedor")):
        if campo not in df.columns:
            continue
        mascara_melhor = validos & (periodos == melhor)
        mascara_pior = validos & (periodos == pior)
        por_grupo_melhor = valores[mascara_melhor].groupby(
            df.loc[mascara_melhor, campo].fillna("Não informado")).sum()
        por_grupo_pior = valores[mascara_pior].groupby(
            df.loc[mascara_pior, campo].fillna("Não informado")).sum()
        grupos = por_grupo_melhor.index.union(por_grupo_pior.index)
        mudancas = (por_grupo_melhor.reindex(grupos, fill_value=0)
                    - por_grupo_pior.reindex(grupos, fill_value=0))
        if mudancas.empty:
            continue
        maior_alta = mudancas.idxmax()
        if float(mudancas.max()) > 0:
            itens.append(_item(
                f"O que mais puxou para cima: {maior_alta} "
                f"({nome_campo})",
                round(float(mudancas.max()), 2), formato=formato,
                detalhe=f"diferença entre {rotulo_mes(melhor)} e "
                        f"{rotulo_mes(pior)}"))
        maior_queda = mudancas.idxmin()
        if float(mudancas.min()) < 0 and maior_queda != maior_alta:
            itens.append(_item(
                f"O que mais caiu: {maior_queda} ({nome_campo})",
                round(float(mudancas.min()), 2), formato=formato,
                detalhe=f"diferença entre {rotulo_mes(melhor)} e "
                        f"{rotulo_mes(pior)}"))
        break
    return _analise(
        titulo,
        "Seu melhor mês contra o pior, com o que mudou entre eles — "
        "para repetir o que funcionou.", itens)
