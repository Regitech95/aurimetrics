"""Relatório agendado por e-mail.

Cada empresa configura dia da semana, horário e e-mail de destino
(rota /api/agendamento, só o dono altera). Este módulo verifica quais
agendamentos venceram e envia um resumo — indicadores e alertas do
relatório mais recente de cada área, com o PDF do relatório mais
recente em anexo quando houver.

Como rodar (sem serviço externo pago):

- Processo contínuo, junto do servidor:
      python agendador.py
  Verifica a cada minuto. No Docker, suba o serviço opcional:
      docker compose --profile agendador up -d

- Ou pelo agendador do sistema (cron), uma verificação por vez:
      python agendador.py --uma-vez
  Ex.: toda segunda às 8h — 0 8 * * 1 cd .../backend && python agendador.py --uma-vez

O horário configurado é o horário local do fuso FUSO_HORARIO
(padrão America/Sao_Paulo). O envio em si usa o SMTP de
email_envio.py; sem SMTP configurado, nada sai e o agendamento não é
marcado como enviado, para tentar de novo na próxima verificação.
Cada agendamento envia no máximo uma vez por dia.
"""

import logging
import os
import sys
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import banco
import email_envio
import planos
from relatorio import _formatar, gerar_pdf

logger = logging.getLogger("aurimetrics.agendador")

DIAS_SEMANA = ["segunda-feira", "terça-feira", "quarta-feira",
               "quinta-feira", "sexta-feira", "sábado", "domingo"]


def fuso_horario():
    nome = os.environ.get("FUSO_HORARIO", "America/Sao_Paulo")
    try:
        return ZoneInfo(nome)
    except Exception:
        logger.warning("Fuso %s não reconhecido; usando UTC.", nome)
        return timezone.utc


def _vencido(agendamento, agora_local):
    """True se hoje é o dia, o horário já passou e ainda não enviou hoje."""
    if agora_local.weekday() != agendamento["dia_semana"]:
        return False
    try:
        hora, minuto = (int(parte) for parte in
                        agendamento["hora"].split(":"))
    except (ValueError, AttributeError):
        return False
    if (agora_local.hour, agora_local.minute) < (hora, minuto):
        return False
    ultimo = agendamento.get("ultimo_envio_em")
    if ultimo:
        try:
            ultimo_local = datetime.fromisoformat(ultimo).astimezone(
                agora_local.tzinfo)
            if ultimo_local.date() == agora_local.date():
                return False
        except ValueError:
            pass
    return True


def _montar_resumo(empresa_nome, registros):
    """Texto do e-mail a partir do relatório mais recente de cada área."""
    if not registros:
        return (
            f"Olá!\n\nEste é o relatório agendado da {empresa_nome} no "
            "Aurimetrics.\n\nAinda não há nenhum dashboard gerado: envie "
            "uma planilha no portal e o próximo relatório já vem com os "
            "indicadores.\n\nAurimetrics"
        )
    partes = [f"Olá!\n\nRelatório agendado da {empresa_nome} no Aurimetrics.\n"]
    for registro in registros:
        resultado = registro["resultado"]
        partes.append(f"\n{registro['modelo_nome']}")
        for kpi in resultado.get("kpis", [])[:6]:
            if isinstance(kpi, dict):
                partes.append(
                    f"- {kpi.get('rotulo', '')}: "
                    f"{_formatar(kpi.get('valor'), kpi.get('formato'))}")
        for alerta in resultado.get("alertas", [])[:10]:
            if isinstance(alerta, dict):
                partes.append(f"! {alerta.get('titulo', '')} — "
                              f"{alerta.get('descricao', '')}")
    partes.append("\nO PDF do relatório mais recente segue em anexo. "
                  "Para ver os dashboards completos, entre no portal.\n\n"
                  "Aurimetrics")
    return "\n".join(partes)


def processar_agendamentos(agora=None, enviar=None):
    """Envia os relatórios vencidos. Devolve quantos saíram.

    agora: momento da verificação (com fuso); padrão, o relógio real.
    enviar: função de envio substituível nos testes; padrão,
    email_envio.enviar_email.
    """
    enviar = enviar or email_envio.enviar_email
    agora_local = (agora or datetime.now(timezone.utc)).astimezone(
        fuso_horario())
    enviados = 0
    for agendamento in banco.listar_agendamentos_ativos():
        if not _vencido(agendamento, agora_local):
            continue
        # Só modelos do plano atual da empresa entram no resumo.
        liberados = planos.modelos_do_plano(
            agendamento.get("empresa_plano"))
        registros = [r for r in banco.ultimos_relatorios_por_modelo(
            agendamento["empresa_id"]) if r["modelo"] in liberados]
        # PDF do relatório mais recente entre as áreas, se houver.
        anexo = None
        if registros:
            mais_recente = max(registros, key=lambda r: r["criado_em"])
            try:
                anexo = ("relatorio-aurimetrics.pdf",
                         gerar_pdf(mais_recente["resultado"]),
                         "application/pdf")
            except Exception:
                logger.exception("Falha ao gerar o PDF do agendamento "
                                 "da empresa %s", agendamento["empresa_id"])
        texto = _montar_resumo(agendamento["empresa_nome"], registros)
        saiu = enviar(agendamento["email_destino"],
                      f"Relatório Aurimetrics — {agendamento['empresa_nome']}",
                      texto, anexo=anexo)
        if saiu:
            banco.registrar_envio_agendamento(
                agendamento["empresa_id"],
                agora_local.astimezone(timezone.utc).isoformat())
            enviados += 1
            logger.info("Relatório agendado enviado (empresa %s).",
                        agendamento["empresa_id"])
        else:
            logger.info("Relatório agendado não enviado (empresa %s); "
                        "tentará de novo na próxima verificação.",
                        agendamento["empresa_id"])
    return enviados


def main():
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    banco.inicializar()
    if "--uma-vez" in sys.argv:
        total = processar_agendamentos()
        logger.info("Verificação concluída: %d relatório(s) enviado(s).",
                    total)
        return
    logger.info("Agendador do Aurimetrics rodando; verificando a cada "
                "minuto (fuso %s).", fuso_horario())
    while True:
        try:
            processar_agendamentos()
        except Exception:
            logger.exception("Falha na verificação de agendamentos")
        time.sleep(60)


if __name__ == "__main__":
    main()
