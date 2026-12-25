"""Saúde financeira, simulador "e se" e qualidade da planilha.

Tudo calculado só com os dados reais da planilha enviada. Quando falta
coluna para um componente, ele simplesmente não entra na conta (e o
motivo aparece na tela) — nenhum número é inventado.
"""

import pandas as pd

from modelos import MODELOS
from processamento import _data, _normalizar_texto, _numero

# Colunas de data e de número de cada modelo, para a validação.
COLUNAS_DATA = {
    "vendas": ["data"],
    "contabilidade": ["data"],
    "advocacia": ["prazo"],
    "financeiro": ["data", "data_pagamento"],
    "estoque": ["ultima_venda"],
    "rh": ["data_admissao"],
    "marketing": ["data"],
    "atendimento": ["data"],
}
COLUNAS_NUMERO = {
    "vendas": ["quantidade", "valor", "custo"],
    "contabilidade": ["valor"],
    "advocacia": ["honorarios"],
    "financeiro": ["valor"],
    "estoque": ["quantidade", "estoque_minimo", "custo", "preco"],
    "rh": ["salario"],
    "marketing": ["investimento", "cliques", "conversoes", "receita"],
    "atendimento": ["tempo_resposta", "satisfacao"],
}
# Valores que não fazem sentido negativos nestas colunas.
COLUNAS_SEM_NEGATIVO = {"valor", "quantidade", "salario", "investimento",
                        "honorarios", "custo", "preco", "estoque_minimo"}


def _vazio(valor):
    if valor is None:
        return True
    try:
        if pd.isna(valor):
            return True
    except (TypeError, ValueError):
        pass
    return isinstance(valor, str) and not valor.strip()


def _rotulo(modelo_id, campo):
    coluna = MODELOS[modelo_id]["colunas"].get(campo, {})
    return coluna.get("rotulo", campo)


def validar_planilha(df, modelo_id):
    """Aponta duplicados, faltantes e datas/números errados.

    Roda sobre a planilha como veio (antes do cálculo descartar
    linhas), para o usuário corrigir a origem em vez de receber um
    relatório silenciosamente errado. Linhas são as da planilha:
    cabeçalho é a linha 1, primeira linha de dados é a linha 2.
    """
    problemas = []
    linhas_com_problema = set()

    def registrar(tipo, titulo, linhas, detalhe):
        if not linhas:
            return
        linhas = sorted(set(int(l) for l in linhas))
        linhas_com_problema.update(linhas)
        problemas.append({
            "tipo": tipo, "titulo": titulo,
            "quantidade": len(linhas),
            "linhas": linhas[:20],
            "detalhe": detalhe,
        })

    # Linhas inteiras repetidas (todas as colunas iguais).
    texto = df.astype(object).where(pd.notna(df), "").astype(str)
    texto = texto.apply(lambda coluna: coluna.str.strip().str.lower())
    duplicadas = texto.duplicated(keep="first")
    registrar(
        "duplicadas", "Linhas duplicadas",
        [i + 2 for i, dup in enumerate(duplicadas) if dup],
        "Linhas idênticas a outra já existente entram duas vezes nas "
        "somas. Confira se foi lançamento repetido.")

    colunas = MODELOS[modelo_id]["colunas"]
    for campo, definicao in colunas.items():
        if campo not in df.columns:
            continue
        serie = df[campo]
        vazios = [i + 2 for i, v in enumerate(serie) if _vazio(v)]
        if definicao["obrigatoria"]:
            registrar(
                "faltando", f"Valor faltando em {_rotulo(modelo_id, campo)}",
                vazios,
                "Coluna obrigatória vazia: a linha entra incompleta "
                "ou é descartada do cálculo.")

    for campo in COLUNAS_DATA.get(modelo_id, []):
        if campo not in df.columns:
            continue
        serie = df[campo]
        convertidas = _data(serie)
        erradas = [i + 2 for i, (original, convertida)
                   in enumerate(zip(serie, convertidas))
                   if not _vazio(original) and pd.isna(convertida)]
        registrar(
            "data_errada", f"Data inválida em {_rotulo(modelo_id, campo)}",
            erradas,
            "Não consegui ler como data (use dd/mm/aaaa). A linha fica "
            "fora dos gráficos por mês.")

    for campo in COLUNAS_NUMERO.get(modelo_id, []):
        if campo not in df.columns:
            continue
        serie = df[campo]
        numeros = _numero(serie)
        # _numero troca inválido por 0; aqui detectamos o inválido de
        # verdade: preenchido, mas não vira número nem zero legítimo.
        invalidos = []
        for i, original in enumerate(serie):
            if _vazio(original):
                continue
            texto_original = str(original).replace("R$", "").strip()
            if texto_original in ("0", "0,0", "0,00", "0.0", "0.00"):
                continue
            if float(numeros.iloc[i]) == 0:
                invalidos.append(i + 2)
        registrar(
            "numero_errado",
            f"Número inválido em {_rotulo(modelo_id, campo)}",
            invalidos,
            "Texto onde devia haver número entra como zero nas somas.")
        if campo in COLUNAS_SEM_NEGATIVO:
            negativos = [i + 2 for i, v in enumerate(numeros) if v < 0]
            registrar(
                "negativo",
                f"Valor negativo em {_rotulo(modelo_id, campo)}",
                negativos,
                "Confira se o sinal está certo; em alguns modelos o "
                "valor é usado pelo módulo.")

    total = int(len(df))
    afetadas = len(linhas_com_problema)
    if not problemas:
        resumo = ("Nenhum problema encontrado: sem duplicados, sem "
                  "faltantes nas colunas obrigatórias e datas/números "
                  "legíveis.")
    else:
        resumo = (f"{afetadas} de {total} linha(s) têm algum problema. "
                  "Corrija na planilha e envie de novo para o número "
                  "sair certo.")
    return {
        "total_linhas": total,
        "linhas_com_problema": afetadas,
        "problemas": problemas,
        "resumo": resumo,
    }


# ---------- Saúde financeira (nota 0-10 com motivos) ----------

def _componente(nome, fracao, peso, motivo_bom, motivo_ruim):
    """fracao de 0 a 1: quanto do peso o componente merece."""
    fracao = max(0.0, min(1.0, float(fracao)))
    return {"nome": nome, "fracao": round(fracao, 3), "peso": peso,
            "motivo": motivo_bom if fracao >= 0.6 else motivo_ruim,
            "positivo": fracao >= 0.6}


def _crescimento(datas, valores):
    """Variação do mês mais recente contra o anterior, ou None."""
    validos = datas.notna()
    if not validos.any():
        return None
    mensal = valores[validos].groupby(
        datas[validos].dt.to_period("M")).sum().sort_index()
    if len(mensal) < 2 or mensal.index[-2] != mensal.index[-1] - 1:
        return None
    anterior, atual = float(mensal.iloc[-2]), float(mensal.iloc[-1])
    if anterior == 0:
        return None
    return (atual - anterior) / abs(anterior)


def _fracao_crescimento(variacao):
    # -50% ou pior = 0; estável = 0,5; +50% ou mais = 1.
    return 0.5 + max(-0.5, min(0.5, variacao))


def saude_financeira(df, modelo_id, qualidade=None, hoje=None):
    """Nota 0-10 a partir dos indicadores que a planilha permite.

    Cada componente tem peso; a nota é a média ponderada só dos
    componentes calculáveis, com o motivo de cada um. Sem dados
    suficientes, devolve nota None e o aviso honesto.
    """
    hoje = hoje if hoje is not None else pd.Timestamp.today().normalize()
    df = df.copy()
    for coluna in ("data", "prazo", "data_pagamento", "ultima_venda",
                   "data_admissao"):
        if coluna in df.columns:
            df[coluna] = _data(df[coluna])
    for coluna in ("valor", "custo", "preco", "quantidade", "salario",
                   "investimento", "receita", "honorarios", "conversoes",
                   "estoque_minimo", "satisfacao", "tempo_resposta"):
        if coluna in df.columns:
            df[coluna] = _numero(df[coluna])
    componentes = []

    def tipo_normalizado():
        return df["tipo"].map(_normalizar_texto)

    if modelo_id == "vendas":
        receita = float(df["valor"].sum())
        variacao = _crescimento(df["data"], df["valor"])
        if variacao is not None:
            componentes.append(_componente(
                "Crescimento da receita", _fracao_crescimento(variacao), 3,
                "A receita do mês mais recente cresceu ou se manteve.",
                "A receita do mês mais recente caiu contra o anterior."))
        if "custo" in df.columns and receita > 0:
            margem = (receita - float(df["custo"].sum())) / receita
            componentes.append(_componente(
                "Margem sobre a receita", margem / 0.4, 3,
                "A margem (receita menos custo) está saudável.",
                "A margem está apertada: o custo consome quase toda "
                "a receita."))
        if "cliente" in df.columns and receita > 0:
            maior = float(df.groupby("cliente")["valor"].sum().max())
            concentracao = maior / receita
            componentes.append(_componente(
                "Concentração em um cliente", 1 - concentracao, 2,
                "A receita não depende de um cliente só.",
                "Um cliente concentra grande parte da receita; se ele "
                "sair, o caixa sente."))
    elif modelo_id == "contabilidade":
        tipo = tipo_normalizado()
        receitas = float(df.loc[tipo.isin(
            ["receita", "entrada", "credito", "r"]), "valor"].abs().sum())
        despesas = float(df.loc[tipo.isin(
            ["despesa", "saida", "debito", "d"]), "valor"].abs().sum())
        if receitas > 0:
            margem = (receitas - despesas) / receitas
            componentes.append(_componente(
                "Saldo sobre as receitas", 0.5 + margem, 4,
                "Entra mais do que sai no período.",
                "As despesas consomem quase tudo (ou mais) do que entra."))
            variacao = _crescimento(
                df["data"],
                df["valor"].abs() * tipo.map(
                    lambda t: 1 if t in ("receita", "entrada", "credito", "r")
                    else -1))
            if variacao is not None:
                componentes.append(_componente(
                    "Tendência do saldo", _fracao_crescimento(variacao), 2,
                    "O saldo mensal está melhorando ou estável.",
                    "O saldo mensal vem piorando."))
    elif modelo_id == "financeiro":
        tipo = tipo_normalizado()
        receber = tipo.isin(["receber", "a receber", "receita", "entrada",
                             "credito"])
        if "status" in df.columns:
            status = df["status"].map(_normalizar_texto)
            quitado = status.isin(["pago", "recebido", "quitado",
                                   "baixado", "sim"])
        else:
            quitado = pd.Series(False, index=df.index)
        abertos = ~quitado
        a_receber = float(df.loc[abertos & receber, "valor"].abs().sum())
        a_pagar = float(df.loc[abertos & ~receber, "valor"].abs().sum())
        if a_receber + a_pagar > 0:
            componentes.append(_componente(
                "Saldo previsto em aberto",
                0.5 + (a_receber - a_pagar) / (a_receber + a_pagar), 3,
                "O que há para receber cobre o que há para pagar.",
                "O que há para pagar supera o que há para receber."))
        vencidas = abertos & (df["data"] < hoje)
        total_aberto = float(df.loc[abertos, "valor"].abs().sum())
        if total_aberto > 0:
            fracao_vencida = (float(df.loc[vencidas, "valor"].abs().sum())
                              / total_aberto)
            componentes.append(_componente(
                "Contas vencidas em aberto", 1 - fracao_vencida, 3,
                "Pouco do valor em aberto está vencido.",
                "Grande parte do valor em aberto já venceu."))
    elif modelo_id == "estoque":
        total = len(df)
        if total:
            zerados = float((df["quantidade"] <= 0).mean())
            componentes.append(_componente(
                "Itens zerados", 1 - zerados, 3,
                "Quase nenhum item está zerado.",
                "Muitos itens estão zerados: venda perdida na prateleira."))
            if "estoque_minimo" in df.columns:
                abaixo = float(((df["quantidade"] > 0) &
                                (df["quantidade"] < df["estoque_minimo"])
                                ).mean())
                componentes.append(_componente(
                    "Itens abaixo do mínimo", 1 - abaixo, 2,
                    "Poucos itens estão abaixo do estoque mínimo.",
                    "Muitos itens estão abaixo do mínimo e perto de acabar."))
    elif modelo_id == "advocacia":
        if "status" in df.columns:
            status = df["status"].map(_normalizar_texto)
            ativos = ~status.isin(["encerrado", "concluido", "arquivado",
                                   "finalizado"])
        else:
            ativos = pd.Series(True, index=df.index)
        if "prazo" in df.columns and int(ativos.sum()):
            vencidos = ativos & df["prazo"].notna() & (df["prazo"] < hoje)
            componentes.append(_componente(
                "Prazos em dia",
                1 - float(vencidos.sum()) / float(ativos.sum()), 4,
                "Os prazos dos processos ativos estão em dia.",
                "Há prazos vencidos em processos ativos."))
    elif modelo_id == "rh":
        if "status" in df.columns and len(df):
            status = df["status"].map(_normalizar_texto)
            ativos = status.isin(["ativo", "ativa", "trabalhando"])
            componentes.append(_componente(
                "Quadro ativo", float(ativos.mean()), 2,
                "A maior parte do quadro está ativa.",
                "Muitos registros estão desligados; confira a rotatividade."))
    elif modelo_id == "marketing":
        investimento = float(df["investimento"].sum())
        if investimento > 0 and "receita" in df.columns:
            retorno = float(df["receita"].sum()) / investimento
            componentes.append(_componente(
                "Retorno sobre o investimento", retorno / 3, 4,
                "Cada real investido volta multiplicado em receita.",
                "O retorno está baixo para o valor investido."))
        if investimento > 0 and "conversoes" in df.columns:
            componentes.append(_componente(
                "Conversões geradas",
                1.0 if float(df["conversoes"].sum()) > 0 else 0.0, 2,
                "As campanhas estão gerando conversão.",
                "Houve investimento sem nenhuma conversão."))
    elif modelo_id == "atendimento":
        if len(df):
            status = df["status"].map(_normalizar_texto)
            resolvidos = status.isin(["resolvido", "concluido", "fechado",
                                      "finalizado", "atendido"])
            componentes.append(_componente(
                "Taxa de resolução", float(resolvidos.mean()), 3,
                "A maioria dos atendimentos é resolvida.",
                "Muitos atendimentos ficam abertos."))
        if "satisfacao" in df.columns:
            notas = df["satisfacao"][df["satisfacao"] > 0]
            if not notas.empty:
                componentes.append(_componente(
                    "Satisfação do cliente", float(notas.mean()) / 5, 3,
                    "Os clientes avaliam bem o atendimento.",
                    "A satisfação está abaixo do esperado."))
        if "tempo_resposta" in df.columns:
            tempos = df["tempo_resposta"][df["tempo_resposta"] > 0]
            if not tempos.empty:
                # Até 1h = ótimo; 24h ou mais = zero neste componente.
                componentes.append(_componente(
                    "Tempo de resposta",
                    1 - min(float(tempos.mean()), 24) / 24, 2,
                    "O cliente é respondido rápido.",
                    "A resposta demora e o cliente espera."))

    if qualidade and qualidade.get("total_linhas"):
        fracao_limpa = 1 - (qualidade["linhas_com_problema"]
                            / qualidade["total_linhas"])
        componentes.append(_componente(
            "Qualidade dos dados", fracao_limpa, 1,
            "A planilha veio limpa, sem duplicados nem faltantes.",
            "A planilha tem problemas que distorcem os números."))

    if not componentes:
        return {"nota": None, "componentes": [],
                "aviso": "A planilha não tem dados suficientes para "
                         "calcular a nota de saúde."}
    peso_total = sum(c["peso"] for c in componentes)
    nota = round(10 * sum(c["fracao"] * c["peso"]
                          for c in componentes) / peso_total, 1)
    if nota >= 8:
        leitura = "Saúde boa: os indicadores da planilha estão a favor."
    elif nota >= 6:
        leitura = "Saúde razoável: funciona, com pontos para melhorar."
    elif nota >= 4:
        leitura = "Atenção: há sinais de aperto nos indicadores."
    else:
        leitura = "Saúde frágil: os indicadores pedem ação rápida."
    return {"nota": nota, "leitura": leitura,
            "componentes": componentes, "aviso": None}


# ---------- Simulador "e se" ----------

def _base_simulador(df, modelo_id):
    """(receita, despesa, rotulo_receita, rotulo_despesa, aviso)."""
    df = df.copy()
    for coluna in ("valor", "custo", "investimento", "receita",
                   "honorarios"):
        if coluna in df.columns:
            df[coluna] = _numero(df[coluna])
    if modelo_id == "vendas":
        receita = float(df["valor"].sum())
        if "custo" in df.columns:
            return receita, float(df["custo"].sum()), "Receita", "Custo", None
        return receita, None, "Receita", "Custo", (
            "Sem a coluna Custo total, a simulação mostra só a receita. "
            "Adicione o custo para simular o lucro.")
    if modelo_id == "contabilidade":
        tipo = df["tipo"].map(_normalizar_texto)
        receitas = float(df.loc[tipo.isin(
            ["receita", "entrada", "credito", "r"]), "valor"].abs().sum())
        despesas = float(df.loc[tipo.isin(
            ["despesa", "saida", "debito", "d"]), "valor"].abs().sum())
        return receitas, despesas, "Receitas", "Despesas", None
    if modelo_id == "financeiro":
        tipo = df["tipo"].map(_normalizar_texto)
        receber = tipo.isin(["receber", "a receber", "receita", "entrada",
                             "credito"])
        if "status" in df.columns:
            status = df["status"].map(_normalizar_texto)
            quitado = status.isin(["pago", "recebido", "quitado",
                                   "baixado", "sim"])
        else:
            quitado = pd.Series(False, index=df.index)
        abertos = ~quitado
        return (float(df.loc[abertos & receber, "valor"].abs().sum()),
                float(df.loc[abertos & ~receber, "valor"].abs().sum()),
                "A receber (em aberto)", "A pagar (em aberto)", None)
    if modelo_id == "marketing":
        receita = float(df["receita"].sum()) if "receita" in df.columns else 0.0
        if receita:
            return receita, float(df["investimento"].sum()), \
                "Receita gerada", "Investimento", None
        return None, float(df["investimento"].sum()), \
            "Receita gerada", "Investimento", (
                "Sem a coluna Receita gerada, a simulação mostra só o "
                "investimento.")
    if modelo_id == "advocacia" and "honorarios" in df.columns:
        return float(df["honorarios"].sum()), None, "Honorários", \
            "Despesas", ("A planilha de processos não traz as despesas "
                         "do escritório; a simulação mostra só os "
                         "honorários.")
    return None, None, "Receita", "Despesa", (
        "Este modelo não tem receita e despesa na planilha para simular.")


def simular(receita, despesa, variacao_receita_pct=0,
            corte_despesa_pct=0):
    """Aplica os percentuais e devolve o cenário, sem inventar base."""
    nova_receita = (None if receita is None
                    else round(receita * (1 + variacao_receita_pct / 100), 2))
    nova_despesa = (None if despesa is None
                    else round(despesa * (1 - corte_despesa_pct / 100), 2))
    resultado = None
    if nova_receita is not None and nova_despesa is not None:
        resultado = round(nova_receita - nova_despesa, 2)
    return {"receita": nova_receita, "despesa": nova_despesa,
            "resultado": resultado}


def simulador(df, modelo_id):
    receita, despesa, rotulo_receita, rotulo_despesa, aviso = \
        _base_simulador(df, modelo_id)
    atual = simular(receita, despesa)
    cenarios = [
        {"nome": "Vender 10% mais", **simular(receita, despesa, 10, 0)},
        {"nome": "Cortar 10% da despesa", **simular(receita, despesa, 0, 10)},
        {"nome": "Os dois juntos", **simular(receita, despesa, 10, 10)},
    ]
    return {
        "rotulo_receita": rotulo_receita,
        "rotulo_despesa": rotulo_despesa,
        "receita_atual": None if receita is None else round(receita, 2),
        "despesa_atual": None if despesa is None else round(despesa, 2),
        "resultado_atual": atual["resultado"],
        "cenarios": cenarios,
        "aviso": aviso,
    }
