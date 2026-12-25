"""Planos e módulos do Aurimetrics.

Um sistema só, organizado em pacotes: cada empresa tem um plano e
enxerga na tela (e alcança pela API) somente os módulos e os modelos
de relatório daquele plano.

- Aurimetrics Contabilidade: escritório contábil/financeiro, com a
  carteira de clientes da contabilidade terceirizada.
- Aurimetrics Lojas: comércio, com estoque, filiais e painel para TV.
- Aurimetrics Serviços: prestadores de serviço, atendimento e
  advocacia, com comparação de unidades.
- Aurimetrics Completo: todos os módulos e modelos.

Os módulos-base (dashboard, histórico, alertas, exportações, equipe,
auditoria, metas, agendamento, Google Sheets e planilhas-modelo dos
modelos do plano) estão em todos os planos. O que muda de um plano
para outro são os modelos de relatório e os módulos especializados.

Trocar de plano não apaga nada: relatórios, metas e registros de
módulos fora do plano atual ficam guardados e voltam a aparecer se a
empresa retornar a um plano que os inclua.

Preços aprovados para a assinatura mensal (ver assinaturas.py):
Lojas e Serviços R$ 49/mês, Contabilidade R$ 99/mês e Completo
R$ 149/mês, com 7 dias de teste grátis para contas novas e primeiro
mês grátis para cliente de site da Skyauri. A cobrança em si só liga
quando houver plataforma de pagamento escolhida; até lá nenhuma
cobrança é feita e o dono troca de plano livremente.
"""

# Módulos do sistema, com nome e descrição para a tela de planos.
MODULOS = {
    "dashboard": {
        "nome": "Dashboard de planilhas",
        "descricao": "Envie a planilha e receba indicadores, gráficos, "
                     "análises, saúde financeira e simulador.",
    },
    "historico": {
        "nome": "Histórico de relatórios",
        "descricao": "Dashboards gerados ficam salvos para reabrir depois.",
    },
    "alertas": {
        "nome": "Alertas automáticos",
        "descricao": "Estoque zerado, contas vencendo, prazos chegando "
                     "e outros sinais do negócio.",
    },
    "exportacoes": {
        "nome": "Exportações",
        "descricao": "Relatório em PDF, Excel e apresentação de slides.",
    },
    "equipe": {
        "nome": "Equipe com papéis",
        "descricao": "Dono, membro e leitor, com convite por e-mail.",
    },
    "auditoria": {
        "nome": "Auditoria de ações",
        "descricao": "Quem enviou, excluiu ou alterou o quê, e quando.",
    },
    "metas": {
        "nome": "Meta x realizado",
        "descricao": "Meta do indicador com barra de progresso.",
    },
    "agendamento": {
        "nome": "Relatório agendado por e-mail",
        "descricao": "Resumo com indicadores e alertas + PDF em anexo, "
                     "no dia e horário escolhidos.",
    },
    "google_sheets": {
        "nome": "Importação do Google Sheets",
        "descricao": "Gere o dashboard direto do link da planilha.",
    },
    "planilhas_modelo": {
        "nome": "Planilhas-modelo prontas",
        "descricao": "Modelo .xlsx de cada área do plano para baixar.",
    },
    "contabilidade_terceirizada": {
        "nome": "Contabilidade terceirizada",
        "descricao": "Carteira de clientes do escritório, documentos, "
                     "obrigações, fechamento mensal, honorários, "
                     "tarefas e PDF mensal para o cliente.",
    },
    "comparar_unidades": {
        "nome": "Comparar filiais/unidades",
        "descricao": "Indicadores do relatório mais recente de cada "
                     "unidade, lado a lado.",
    },
    "painel_tv": {
        "nome": "Painel para TV",
        "descricao": "Tela cheia com números grandes e alertas, "
                     "atualizando sozinha.",
    },
}

# Módulos presentes em todos os planos.
MODULOS_BASE = (
    "dashboard", "historico", "alertas", "exportacoes", "equipe",
    "auditoria", "metas", "agendamento", "google_sheets",
    "planilhas_modelo",
)

TODOS_MODELOS = (
    "vendas", "contabilidade", "advocacia", "financeiro", "estoque",
    "rh", "marketing", "atendimento",
)

PLANOS = {
    "contabilidade": {
        "nome": "Aurimetrics Contabilidade",
        "preco_mensal": 99,
        "descricao": "Para escritórios de contabilidade e financeiro "
                     "que atendem várias empresas.",
        "modelos": ("contabilidade", "financeiro", "rh"),
        "modulos": MODULOS_BASE + ("contabilidade_terceirizada",),
    },
    "lojas": {
        "nome": "Aurimetrics Lojas",
        "preco_mensal": 49,
        "descricao": "Para comércio e lojas: vendas, estoque, "
                     "marketing, filiais e painel para TV.",
        "modelos": ("vendas", "estoque", "marketing", "financeiro"),
        "modulos": MODULOS_BASE + ("comparar_unidades", "painel_tv"),
    },
    "servicos": {
        "nome": "Aurimetrics Serviços",
        "preco_mensal": 49,
        "descricao": "Para prestadores de serviço: atendimento, "
                     "advocacia, equipe, marketing e financeiro.",
        "modelos": ("atendimento", "advocacia", "financeiro", "rh",
                    "marketing"),
        "modulos": MODULOS_BASE + ("comparar_unidades",),
    },
    "completo": {
        "nome": "Aurimetrics Completo",
        "preco_mensal": 149,
        "descricao": "Todos os módulos e modelos, para empresas que "
                     "fazem de tudo um pouco.",
        "modelos": TODOS_MODELOS,
        "modulos": tuple(MODULOS),
    },
}

# Contas novas (e empresas criadas antes dos planos) começam no
# Completo; o dono troca quando quiser.
PLANO_PADRAO = "completo"

# Teste grátis de contas novas e primeiro mês grátis para quem já é
# cliente de site da Skyauri (cross-selling).
TESTE_GRATIS_DIAS = 7
PRIMEIRO_MES_GRATIS_DIAS = 30

# Adicional desktop (opcional): o uso pelo navegador já está incluso
# no plano; quem prefere os dados no próprio PC paga a implantação
# (taxa única) mais um adicional mensal sobre o plano. Valores de
# referência, ajustáveis por ambiente (ver assinaturas.py).
DESKTOP_IMPLANTACAO = 297
DESKTOP_ADICIONAL_MENSAL = 29


def preco_mensal(plano):
    return PLANOS[normalizar(plano)]["preco_mensal"]


def plano_valido(plano):
    return plano in PLANOS


def normalizar(plano):
    """Plano desconhecido ou ausente cai no padrão, sem quebrar nada."""
    return plano if plano in PLANOS else PLANO_PADRAO


def modulos_do_plano(plano):
    return PLANOS[normalizar(plano)]["modulos"]


def modelos_do_plano(plano):
    return PLANOS[normalizar(plano)]["modelos"]


def plano_tem_modulo(plano, modulo):
    return modulo in modulos_do_plano(plano)


def plano_tem_modelo(plano, modelo):
    return modelo in modelos_do_plano(plano)


def planos_com_modulo(modulo):
    return [plano_id for plano_id, plano in PLANOS.items()
            if modulo in plano["modulos"]]


def planos_com_modelo(modelo):
    return [plano_id for plano_id, plano in PLANOS.items()
            if modelo in plano["modelos"]]


def resumo_plano(plano):
    """Plano atual da empresa, com módulos e modelos liberados."""
    plano_id = normalizar(plano)
    dados = PLANOS[plano_id]
    return {
        "id": plano_id,
        "nome": dados["nome"],
        "descricao": dados["descricao"],
        "preco_mensal": dados["preco_mensal"],
        "modulos": list(dados["modulos"]),
        "modelos": list(dados["modelos"]),
    }


def listar_planos(nomes_modelos=None):
    """Catálogo completo para a tela de escolha de plano.

    nomes_modelos: {modelo_id: nome} para exibir os modelos de cada
    plano pelo nome, sem este módulo conhecer os modelos em detalhe.
    """
    nomes_modelos = nomes_modelos or {}
    return [
        {
            "id": plano_id,
            "nome": plano["nome"],
            "descricao": plano["descricao"],
            "preco_mensal": plano["preco_mensal"],
            "teste_gratis_dias": TESTE_GRATIS_DIAS,
            "modelos": [{"id": modelo,
                         "nome": nomes_modelos.get(modelo, modelo)}
                        for modelo in plano["modelos"]],
            "modulos": [{"id": modulo,
                         "nome": MODULOS[modulo]["nome"],
                         "descricao": MODULOS[modulo]["descricao"]}
                        for modulo in plano["modulos"]],
        }
        for plano_id, plano in PLANOS.items()
    ]
