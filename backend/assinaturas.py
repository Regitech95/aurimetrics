"""Assinatura mensal do Aurimetrics: teste grátis, ativa ou pausada.

Regras aprovadas:

- Conta nova entra em **teste grátis de 7 dias**; cliente de site da
  Skyauri entra com o **primeiro mês grátis** (30 dias).
- Preços: Lojas e Serviços R$ 49/mês, Contabilidade R$ 99/mês,
  Completo R$ 149/mês (ver planos.py).
- Assinatura **pausada** (teste vencido sem assinar, pagamento que
  falhou ou cancelamento) não apaga nada: a empresa continua entrando
  e consultando tudo o que já gerou (somente leitura); gerar,
  importar, exportar e alterar ficam bloqueados até regularizar.
- Empresas criadas antes das assinaturas entram como ativas sem
  vencimento, porque já usavam o sistema antes da cobrança existir.
- O uso pelo **navegador já está incluso** em todos os planos. O
  **desktop é adicional pago e opcional**, para quem prefere os
  dados no próprio PC: implantação (taxa única, referência
  R$ 297) + adicional mensal sobre o plano (referência R$ 29/mês).
  Valores ajustáveis pelas variáveis DESKTOP_IMPLANTACAO e
  DESKTOP_ADICIONAL_MENSAL.

Pagamento desacoplado: nenhuma plataforma está ligada ainda — a
cobrança só começa quando houver plataforma escolhida (e, para
receber no nome da empresa, CNPJ). Para ligar:

1. Escolha a plataforma e crie nela os produtos/planos com os preços
   acima.
2. Implemente um provedor com a mesma interface de
   ``ProvedorNaoConfigurado`` (criar_checkout) e registre em
   ``obter_provedor`` pelo nome da variável PAGAMENTO_PROVEDOR.
3. Defina PAGAMENTO_WEBHOOK_SEGREDO no ambiente e aponte o aviso
   (webhook) da plataforma para POST /api/pagamentos/webhook,
   traduzindo o aviso dela para o formato normalizado de
   ``processar_evento`` (tipo: pagamento_aprovado, pagamento_falhou
   ou assinatura_cancelada; empresa_id ou provedor_assinatura_id).
   O aviso precisa vir assinado com HMAC-SHA256 do corpo no
   cabeçalho X-Assinatura-Webhook.
4. Nunca guarde número de cartão: quem guarda é a plataforma.

Sem PAGAMENTO_PROVEDOR, o botão de assinar responde que a cobrança
ainda não foi ligada — nenhum link falso é entregue ao cliente.
"""

import hashlib
import hmac
import math
import os
from datetime import datetime, timedelta, timezone

import banco
import planos

STATUS = ("teste", "ativa", "pausada")
PERIODO_DIAS = 30


def _agora():
    return datetime.now(timezone.utc)


def _momento(texto):
    if not texto:
        return None
    try:
        momento = datetime.fromisoformat(texto)
    except ValueError:
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento


def status_efetivo(assinatura, agora=None):
    """Status valendo agora: teste ou período vencidos viram pausada.

    O vencimento é calculado na leitura, sem depender de rotina que
    rode de tempos em tempos para virar o status no banco.
    """
    if not assinatura:
        return "pausada"
    agora = agora or _agora()
    status = assinatura.get("status") or "pausada"
    if status == "teste":
        fim = _momento(assinatura.get("teste_fim_em"))
        return "teste" if fim and fim > agora else "pausada"
    if status == "ativa":
        fim = _momento(assinatura.get("periodo_fim_em"))
        # Sem vencimento = empresa anterior às assinaturas.
        if fim is None or fim > agora:
            return "ativa"
        return "pausada"
    return "pausada"


def acesso_liberado(assinatura, agora=None):
    return status_efetivo(assinatura, agora) in ("teste", "ativa")


def precos_desktop():
    """Implantação (taxa única) e adicional mensal do desktop.

    Referência em planos.py; DESKTOP_IMPLANTACAO e
    DESKTOP_ADICIONAL_MENSAL no ambiente ajustam sem mexer no código.
    """
    def _valor(variavel, padrao):
        try:
            return max(0, int(os.environ.get(variavel, "")))
        except ValueError:
            return padrao
    return {
        "implantacao": _valor("DESKTOP_IMPLANTACAO",
                              planos.DESKTOP_IMPLANTACAO),
        "adicional_mensal": _valor("DESKTOP_ADICIONAL_MENSAL",
                                   planos.DESKTOP_ADICIONAL_MENSAL),
    }


def resumo_assinatura(empresa_id, agora=None):
    """Assinatura da empresa pronta para a tela (sem dado do provedor
    que não interessa ao cliente)."""
    assinatura = banco.obter_assinatura(empresa_id)
    agora = agora or _agora()
    if assinatura is None:
        preco = planos.preco_mensal(planos.PLANO_PADRAO)
        return {"status": "pausada", "plano": planos.PLANO_PADRAO,
                "preco_mensal": preco,
                "desktop": {"ativo": False, **precos_desktop()},
                "preco_total_mensal": preco,
                "dias_restantes": 0, "vencimento_em": None,
                "pagamento_ligado": pagamento_ligado()}
    status = status_efetivo(assinatura, agora)
    vencimento = None
    if assinatura["status"] == "teste":
        vencimento = _momento(assinatura.get("teste_fim_em"))
    elif assinatura["status"] == "ativa":
        vencimento = _momento(assinatura.get("periodo_fim_em"))
    dias = 0
    if vencimento and vencimento > agora:
        dias = math.ceil((vencimento - agora).total_seconds() / 86400)
    preco = planos.preco_mensal(assinatura.get("plano"))
    desktop_ativo = bool(assinatura.get("desktop"))
    precos = precos_desktop()
    return {
        "status": status,
        "plano": planos.normalizar(assinatura.get("plano")),
        "preco_mensal": preco,
        "desktop": {"ativo": desktop_ativo, **precos},
        "preco_total_mensal": preco + (
            precos["adicional_mensal"] if desktop_ativo else 0),
        "origem": assinatura.get("origem") or "cadastro",
        "dias_restantes": dias,
        "vencimento_em": vencimento.isoformat() if vencimento else None,
        "pagamento_ligado": pagamento_ligado(),
    }


# ---------- Provedor de pagamento (desacoplado) ----------

class PagamentoNaoLigado(Exception):
    """Cobrança ainda não configurada: nada é cobrado nem prometido."""


class ProvedorNaoConfigurado:
    nome = ""

    def criar_checkout(self, empresa_id, plano, email, desktop=False):
        raise PagamentoNaoLigado(
            "A cobrança ainda não foi ligada. Seu teste grátis "
            "continua valendo e nada será cobrado agora.")


def pagamento_ligado():
    return bool(os.environ.get("PAGAMENTO_PROVEDOR", "").strip())


def obter_provedor():
    """Provedor escolhido em PAGAMENTO_PROVEDOR.

    Nenhum provedor real está implementado ainda: quando a plataforma
    for escolhida, a implementação entra aqui sem mudar as rotas.
    """
    return ProvedorNaoConfigurado()


def iniciar_checkout(empresa_id, plano, email, desktop=False):
    """Devolve a URL de pagamento da plataforma, ou levanta
    PagamentoNaoLigado enquanto a cobrança não estiver ligada.

    Com desktop=True, o checkout inclui a implantação (taxa única)
    mais o adicional mensal do desktop sobre o plano.
    """
    if not pagamento_ligado():
        raise PagamentoNaoLigado(
            "A cobrança ainda não foi ligada. Seu teste grátis "
            "continua valendo e nada será cobrado agora.")
    return obter_provedor().criar_checkout(
        empresa_id, plano, email, desktop=desktop)


def assinatura_webhook_valida(corpo, assinatura_recebida):
    """Confere o HMAC-SHA256 do corpo com o segredo do ambiente.

    Sem segredo configurado, nenhum aviso é aceito.
    """
    segredo = os.environ.get("PAGAMENTO_WEBHOOK_SEGREDO", "")
    if not segredo or not assinatura_recebida:
        return False
    esperado = hmac.new(segredo.encode("utf-8"), corpo,
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, assinatura_recebida.strip())


def processar_evento(evento, agora=None):
    """Aplica um aviso normalizado da plataforma de pagamento.

    Formato esperado: {"provedor", "evento_id", "tipo",
    "empresa_id" ou "provedor_assinatura_id", "plano" (opcional)}.
    Tipos: pagamento_aprovado (ativa por 30 dias a partir do fim do
    período atual, se ainda vigente), pagamento_falhou e
    assinatura_cancelada (pausam sem apagar dados). Evento repetido
    é ignorado. Devolve (aplicado, detalhe).
    """
    agora = agora or _agora()
    provedor = str(evento.get("provedor") or "").strip()
    evento_id = str(evento.get("evento_id") or "").strip()
    tipo = str(evento.get("tipo") or "").strip()
    if not provedor or not evento_id or tipo not in (
            "pagamento_aprovado", "pagamento_falhou",
            "assinatura_cancelada"):
        return False, "evento_invalido"
    empresa_id = evento.get("empresa_id")
    if not empresa_id:
        empresa_id = banco.buscar_empresa_por_assinatura_provedor(
            provedor, str(evento.get("provedor_assinatura_id") or ""))
    if not empresa_id or banco.obter_assinatura(empresa_id) is None:
        return False, "empresa_nao_encontrada"
    if not banco.registrar_evento_assinatura(
            provedor, evento_id, empresa_id, tipo):
        return False, "evento_repetido"
    atual = banco.obter_assinatura(empresa_id)
    if tipo == "pagamento_aprovado":
        fim_atual = _momento(atual.get("periodo_fim_em"))
        base = fim_atual if fim_atual and fim_atual > agora else agora
        campos = {
            "status": "ativa",
            "periodo_fim_em": (base + timedelta(days=PERIODO_DIAS)
                               ).isoformat(),
            "provedor": provedor,
        }
        if planos.plano_valido(evento.get("plano")):
            campos["plano"] = evento["plano"]
            banco.definir_plano_empresa(empresa_id, evento["plano"])
        if evento.get("provedor_assinatura_id"):
            campos["provedor_assinatura_id"] = str(
                evento["provedor_assinatura_id"])
        if evento.get("desktop") is True:
            campos["desktop"] = 1
        banco.atualizar_assinatura(empresa_id, **campos)
    else:
        banco.atualizar_assinatura(empresa_id, status="pausada",
                                   provedor=provedor)
    return True, tipo
