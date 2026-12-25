"""Regras da contabilidade terceirizada.

Carteira de clientes do escritório, calendário de obrigações,
fechamento mensal, honorários e tarefas — calculados dos registros
reais guardados no banco. Este módulo não conhece HTTP nem SQL:
recebe as listas já filtradas pela empresa da sessão e devolve os
resumos prontos para a tela e para o relatório do cliente.
"""

import calendar
import re
from datetime import date

COMPETENCIA_VALIDA = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
DATA_VALIDA = re.compile(r"^\d{4}-\d{2}-\d{2}$")

ROTULOS_FECHAMENTO_MANUAL = {
    "lancamentos_conferidos": "Lançamentos conferidos",
    "impostos_calculados": "Impostos calculados",
    "folha_fechada": "Folha de pagamento fechada",
    "relatorios_enviados": "Relatórios enviados ao cliente",
}


def competencia_valida(valor):
    return isinstance(valor, str) and bool(COMPETENCIA_VALIDA.match(valor))


def data_valida(valor):
    if not isinstance(valor, str) or not DATA_VALIDA.match(valor):
        return False
    try:
        date.fromisoformat(valor)
    except ValueError:
        return False
    return True


def vencimento_honorario(competencia, dia):
    """Data de vencimento do honorário, respeitando o fim do mês."""
    ano, mes = (int(parte) for parte in competencia.split("-"))
    ultimo_dia = calendar.monthrange(ano, mes)[1]
    return date(ano, mes, min(max(int(dia), 1), ultimo_dia)).isoformat()


def documentos_esperados(cliente):
    texto = cliente.get("documentos_esperados") or ""
    return [parte.strip() for parte in texto.split(",") if parte.strip()]


def _normalizar(texto):
    return " ".join(str(texto).strip().lower().split())


def status_documentos(cliente, documentos):
    """O que o cliente já enviou e o que falta na competência."""
    esperados = documentos_esperados(cliente)
    recebidos = [d for d in documentos
                 if d["cliente_id"] == cliente["id"]]
    tipos_recebidos = {_normalizar(d["tipo_documento"]) for d in recebidos}
    faltando = [doc for doc in esperados
                if _normalizar(doc) not in tipos_recebidos]
    return {
        "esperados": esperados,
        "recebidos": recebidos,
        "faltando": faltando,
        "completo": bool(esperados) and not faltando,
        "sem_lista": not esperados,
    }


def _situacao_prazo(vencimento, hoje, concluido=False):
    if concluido:
        return "concluida"
    if vencimento < hoje.isoformat():
        return "atrasada"
    if vencimento == hoje.isoformat():
        return "vence_hoje"
    return "em_dia"


def enriquecer_obrigacoes(obrigacoes, hoje=None):
    hoje = hoje or date.today()
    resultado = []
    for obrigacao in obrigacoes:
        situacao = _situacao_prazo(
            obrigacao["vencimento"], hoje,
            obrigacao["status"] == "concluida")
        resultado.append({**obrigacao, "situacao": situacao})
    return resultado


def enriquecer_tarefas(tarefas, hoje=None):
    hoje = hoje or date.today()
    resultado = []
    for tarefa in tarefas:
        situacao = _situacao_prazo(
            tarefa["prazo"], hoje, tarefa["status"] == "concluida")
        resultado.append({**tarefa, "situacao": situacao})
    return resultado


def enriquecer_honorarios(honorarios, hoje=None):
    hoje = hoje or date.today()
    resultado = []
    for honorario in honorarios:
        if honorario.get("pago_em"):
            situacao = "pago"
        elif honorario["vencimento"] < hoje.isoformat():
            situacao = "atrasado"
        elif honorario["vencimento"] == hoje.isoformat():
            situacao = "vence_hoje"
        else:
            situacao = "em_aberto"
        resultado.append({**honorario, "situacao": situacao})
    return resultado


def resumo_honorarios(honorarios):
    """Totais do escritório e receita por cliente, dos registros reais."""
    pagos = [h for h in honorarios if h["situacao"] == "pago"]
    atrasados = [h for h in honorarios if h["situacao"] == "atrasado"]
    abertos = [h for h in honorarios if h["situacao"] != "pago"]
    por_cliente = {}
    for honorario in honorarios:
        registro = por_cliente.setdefault(
            honorario["cliente_nome"],
            {"cliente_nome": honorario["cliente_nome"], "cobrado": 0.0,
             "recebido": 0.0, "em_aberto": 0.0})
        registro["cobrado"] += float(honorario["valor"])
        if honorario["situacao"] == "pago":
            registro["recebido"] += float(honorario["valor"])
        else:
            registro["em_aberto"] += float(honorario["valor"])
    receita_por_cliente = sorted(
        ({**r,
          "cobrado": round(r["cobrado"], 2),
          "recebido": round(r["recebido"], 2),
          "em_aberto": round(r["em_aberto"], 2)}
         for r in por_cliente.values()),
        key=lambda r: r["recebido"], reverse=True)
    return {
        "total_cobrado": round(sum(float(h["valor"])
                                   for h in honorarios), 2),
        "total_recebido": round(sum(float(h["valor"]) for h in pagos), 2),
        "total_em_aberto": round(sum(float(h["valor"])
                                     for h in abertos), 2),
        "total_atrasado": round(sum(float(h["valor"])
                                    for h in atrasados), 2),
        "quantidade_atrasada": len(atrasados),
        "receita_por_cliente": receita_por_cliente,
    }


def montar_carteira(clientes, documentos, obrigacoes, honorarios, tarefas,
                    hoje=None):
    """Visão de todas as empresas atendidas numa competência."""
    hoje = hoje or date.today()
    obrigacoes = enriquecer_obrigacoes(obrigacoes, hoje)
    honorarios = enriquecer_honorarios(honorarios, hoje)
    tarefas = enriquecer_tarefas(tarefas, hoje)
    carteira = []
    for cliente in clientes:
        docs = status_documentos(cliente, documentos)
        obrigacoes_cliente = [o for o in obrigacoes
                              if o["cliente_id"] == cliente["id"]]
        honorario_cliente = next(
            (h for h in honorarios if h["cliente_id"] == cliente["id"]),
            None)
        tarefas_cliente = [t for t in tarefas
                           if t["cliente_id"] == cliente["id"]
                           and t["status"] == "aberta"]
        pendencias = []
        if docs["faltando"]:
            pendencias.append(
                "Documentos faltando: " + ", ".join(docs["faltando"]))
        atrasadas = [o for o in obrigacoes_cliente
                     if o["situacao"] == "atrasada"]
        if atrasadas:
            pendencias.append(
                f"{len(atrasadas)} obrigação(ões) atrasada(s)")
        if honorario_cliente and honorario_cliente["situacao"] == "atrasado":
            pendencias.append("Honorário atrasado")
        tarefas_atrasadas = [t for t in tarefas_cliente
                             if t["situacao"] == "atrasada"]
        if tarefas_atrasadas:
            pendencias.append(
                f"{len(tarefas_atrasadas)} tarefa(s) atrasada(s)")
        carteira.append({
            **cliente,
            "documentos": {
                "esperados": docs["esperados"],
                "recebidos": [d["tipo_documento"]
                              for d in docs["recebidos"]],
                "faltando": docs["faltando"],
                "completo": docs["completo"],
                "sem_lista": docs["sem_lista"],
            },
            "obrigacoes_pendentes": len(
                [o for o in obrigacoes_cliente
                 if o["status"] != "concluida"]),
            "obrigacoes_atrasadas": len(atrasadas),
            "honorario": honorario_cliente,
            "tarefas_abertas": len(tarefas_cliente),
            "tarefas_atrasadas": len(tarefas_atrasadas),
            "pendencias": pendencias,
            "em_dia": not pendencias,
        })
    return carteira


def montar_fechamento(cliente, competencia, documentos, obrigacoes,
                      honorario, tarefas, itens_manuais, hoje=None):
    """Checklist do fechamento mensal: automático + manual."""
    hoje = hoje or date.today()
    docs = status_documentos(cliente, documentos)
    obrigacoes = enriquecer_obrigacoes(obrigacoes, hoje)
    tarefas_abertas = [t for t in enriquecer_tarefas(tarefas, hoje)
                       if t["status"] == "aberta"]
    itens = []

    if docs["sem_lista"]:
        itens.append({
            "chave": "documentos", "rotulo": "Documentos do cliente",
            "origem": "automatico", "concluido": False,
            "detalhe": "Defina os documentos esperados no cadastro do "
                       "cliente para acompanhar o envio."})
    else:
        itens.append({
            "chave": "documentos", "rotulo": "Documentos do cliente",
            "origem": "automatico", "concluido": docs["completo"],
            "detalhe": ("Todos recebidos." if docs["completo"] else
                        "Faltando: " + ", ".join(docs["faltando"]))})

    pendentes = [o for o in obrigacoes if o["status"] != "concluida"]
    itens.append({
        "chave": "obrigacoes", "rotulo": "Obrigações da competência",
        "origem": "automatico",
        "concluido": bool(obrigacoes) and not pendentes,
        "detalhe": ("Nenhuma obrigação cadastrada nesta competência."
                    if not obrigacoes else
                    "Todas concluídas." if not pendentes else
                    f"{len(pendentes)} pendente(s): "
                    + ", ".join(o["titulo"] for o in pendentes[:5]))})

    for chave, rotulo in ROTULOS_FECHAMENTO_MANUAL.items():
        registro = itens_manuais.get(chave, {})
        itens.append({
            "chave": chave, "rotulo": rotulo, "origem": "manual",
            "concluido": bool(registro.get("concluido")),
            "detalhe": ""})

    if honorario is None:
        detalhe_honorario = "Honorário da competência ainda não gerado."
        honorario_ok = False
    else:
        enriquecido = enriquecer_honorarios([honorario], hoje)[0]
        honorario_ok = enriquecido["situacao"] == "pago"
        detalhe_honorario = {
            "pago": "Honorário pago.",
            "atrasado": "Honorário atrasado.",
            "vence_hoje": "Honorário vence hoje.",
            "em_aberto": "Honorário em aberto.",
        }[enriquecido["situacao"]]
    itens.append({
        "chave": "honorario", "rotulo": "Honorário do escritório",
        "origem": "automatico", "concluido": honorario_ok,
        "detalhe": detalhe_honorario})

    itens.append({
        "chave": "tarefas", "rotulo": "Tarefas da equipe",
        "origem": "automatico", "concluido": not tarefas_abertas,
        "detalhe": ("Nenhuma tarefa aberta para este cliente."
                    if not tarefas_abertas else
                    f"{len(tarefas_abertas)} tarefa(s) aberta(s).")})

    concluidos = sum(1 for item in itens if item["concluido"])
    return {
        "cliente_id": cliente["id"],
        "cliente_nome": cliente["nome"],
        "competencia": competencia,
        "itens": itens,
        "concluidos": concluidos,
        "total_itens": len(itens),
        "percentual": round(concluidos / len(itens) * 100) if itens else 0,
        "fechado": concluidos == len(itens),
        "faltando": [item["rotulo"] for item in itens
                     if not item["concluido"]],
    }
