"""Testes do lançamento sem custo: preços aprovados, teste grátis de
7 dias, primeiro mês grátis para cliente de site, assinatura pausada
em somente leitura sem apagar dados, checkout sem link falso,
webhook de pagamento assinado e idempotente, página de vendas e
modo desktop/local.
"""

import hashlib
import hmac
import io
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
RAIZ = os.path.join(os.path.dirname(__file__), "..")


@pytest.fixture()
def cliente(tmp_path, monkeypatch):
    monkeypatch.setenv("AURIMETRICS_BANCO", str(tmp_path / "teste.db"))
    monkeypatch.delenv("PAGAMENTO_PROVEDOR", raising=False)
    monkeypatch.delenv("PAGAMENTO_WEBHOOK_SEGREDO", raising=False)
    monkeypatch.delenv("CODIGO_CLIENTE_SITE", raising=False)
    import banco
    banco.inicializar()
    import app as servidor
    servidor.app.config["TESTING"] = True
    with servidor.app.test_client() as cliente_teste:
        yield cliente_teste


def cadastrar(cliente, plano="lojas", email="ana@loja.com.br", **extra):
    corpo = {"empresa": "Loja Alfa", "nome": "Ana", "email": email,
             "senha": "senha-forte-123", "plano": plano, **extra}
    return cliente.post("/api/cadastro", json=corpo)


def csrf_de(cliente):
    return cliente.get("/api/eu").get_json()["csrf"]


def enviar_vendas(cliente):
    conteudo = ("Data;Produto;Quantidade;Valor\n"
                "05/01/2026;Camiseta;2;100,00\n").encode("utf-8")
    return cliente.post(
        "/api/processar",
        data={"planilha": (io.BytesIO(conteudo), "vendas.csv"),
              "modelo": "vendas"},
        headers={"X-CSRF-Token": csrf_de(cliente)},
        content_type="multipart/form-data")


def pausar_assinatura(email="ana@loja.com.br"):
    import banco
    usuario = banco.buscar_usuario_por_email(email)
    banco.atualizar_assinatura(usuario["empresa_id"], status="pausada")
    return usuario["empresa_id"]


# ---------- Preços aprovados ----------

def test_precos_aprovados_nos_planos_e_catalogo(cliente):
    import planos
    assert planos.preco_mensal("lojas") == 49
    assert planos.preco_mensal("servicos") == 49
    assert planos.preco_mensal("contabilidade") == 99
    assert planos.preco_mensal("completo") == 149
    assert planos.TESTE_GRATIS_DIAS == 7
    catalogo = cliente.get("/api/planos").get_json()["planos"]
    precos = {p["id"]: p["preco_mensal"] for p in catalogo}
    assert precos == {"contabilidade": 99, "lojas": 49,
                      "servicos": 49, "completo": 149}
    assert all(p["teste_gratis_dias"] == 7 for p in catalogo)


# ---------- Teste grátis ----------

def test_conta_nova_entra_em_teste_de_7_dias(cliente):
    resposta = cadastrar(cliente)
    assert resposta.status_code == 201
    assinatura = resposta.get_json()["empresa"]["assinatura"]
    assert assinatura["status"] == "teste"
    assert assinatura["dias_restantes"] == 7
    assert assinatura["preco_mensal"] == 49
    assert assinatura["pagamento_ligado"] is False
    # Durante o teste, gera relatório normalmente.
    assert enviar_vendas(cliente).status_code == 200
    minha = cliente.get("/api/assinatura").get_json()["assinatura"]
    assert minha["status"] == "teste"


def test_cliente_de_site_entra_com_primeiro_mes_gratis(cliente):
    resposta = cadastrar(cliente, cliente_site=True)
    assinatura = resposta.get_json()["empresa"]["assinatura"]
    assert assinatura["status"] == "teste"
    assert assinatura["dias_restantes"] == 30
    assert assinatura["origem"] == "cliente_site"


def test_codigo_cliente_site_quando_configurado(cliente, monkeypatch):
    monkeypatch.setenv("CODIGO_CLIENTE_SITE", "SITE-2026")
    errado = cadastrar(cliente, cliente_site=True,
                       codigo_cliente_site="outro")
    assert errado.status_code == 400
    certo = cadastrar(cliente, cliente_site=True,
                      codigo_cliente_site="SITE-2026")
    assert certo.status_code == 201
    assert certo.get_json()["empresa"]["assinatura"][
        "dias_restantes"] == 30


def test_teste_vencido_pausa_sem_apagar(cliente):
    cadastrar(cliente)
    assert enviar_vendas(cliente).status_code == 200
    import banco
    usuario = banco.buscar_usuario_por_email("ana@loja.com.br")
    vencido = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    banco.atualizar_assinatura(usuario["empresa_id"],
                               teste_fim_em=vencido)
    assinatura = cliente.get("/api/assinatura").get_json()["assinatura"]
    assert assinatura["status"] == "pausada"
    # Somente leitura: histórico continua consultável...
    historico = cliente.get("/api/historico")
    assert historico.status_code == 200
    assert len(historico.get_json()["relatorios"]) == 1
    assert cliente.get("/api/alertas").status_code == 200
    assert cliente.get("/api/eu").status_code == 200
    # ...mas gerar de novo responde 402 claro, sem apagar nada.
    bloqueado = enviar_vendas(cliente)
    assert bloqueado.status_code == 402
    assert bloqueado.get_json()["codigo"] == "assinatura_pausada"
    historico = cliente.get("/api/historico").get_json()["relatorios"]
    assert len(historico) == 1


def test_pausada_bloqueia_alteracao_mas_libera_sair_e_trocar_plano(cliente):
    cadastrar(cliente)
    pausar_assinatura()
    csrf = csrf_de(cliente)
    # Exportar e alterar ficam bloqueados.
    exportar = cliente.post(
        "/api/relatorio-pdf", json={"resultado": {}},
        headers={"X-CSRF-Token": csrf})
    assert exportar.status_code == 402
    meta = cliente.put(
        "/api/metas", json={"modelo": "vendas", "indicador": "Receita",
                            "valor_meta": 1000},
        headers={"X-CSRF-Token": csrf})
    assert meta.status_code == 402
    # Trocar de plano e sair continuam funcionando.
    troca = cliente.put("/api/plano", json={"plano": "completo"},
                        headers={"X-CSRF-Token": csrf})
    assert troca.status_code == 200
    assert troca.get_json()["assinatura"]["preco_mensal"] == 149
    sair = cliente.post("/api/sair", headers={"X-CSRF-Token": csrf})
    assert sair.status_code == 200


# ---------- Checkout sem cobrança ligada ----------

def test_checkout_sem_pagamento_ligado_nao_entrega_link_falso(cliente):
    cadastrar(cliente)
    resposta = cliente.post(
        "/api/assinatura/checkout", json={"plano": "lojas"},
        headers={"X-CSRF-Token": csrf_de(cliente)})
    assert resposta.status_code == 503
    dados = resposta.get_json()
    assert dados["codigo"] == "pagamento_nao_ligado"
    assert "url_pagamento" not in dados
    assert "nada será cobrado" in dados["erro"]


# ---------- Webhook de pagamento ----------

def _webhook(cliente, evento, segredo="segredo-teste"):
    corpo = json.dumps(evento).encode("utf-8")
    assinatura = hmac.new(segredo.encode("utf-8"), corpo,
                          hashlib.sha256).hexdigest()
    return cliente.post(
        "/api/pagamentos/webhook", data=corpo,
        content_type="application/json",
        headers={"X-Assinatura-Webhook": assinatura})


def test_webhook_sem_segredo_configurado_recusa(cliente):
    cadastrar(cliente)
    resposta = _webhook(cliente, {
        "provedor": "exemplo", "evento_id": "evt-1",
        "tipo": "pagamento_aprovado", "empresa_id": 1})
    assert resposta.status_code == 401


def test_webhook_pagamento_aprovado_ativa_e_repetido_ignora(
        cliente, monkeypatch):
    monkeypatch.setenv("PAGAMENTO_WEBHOOK_SEGREDO", "segredo-teste")
    cadastrar(cliente)
    empresa_id = pausar_assinatura()
    evento = {"provedor": "exemplo", "evento_id": "evt-10",
              "tipo": "pagamento_aprovado", "empresa_id": empresa_id,
              "provedor_assinatura_id": "assinatura-1"}
    resposta = _webhook(cliente, evento)
    assert resposta.status_code == 200
    assert resposta.get_json()["aplicado"] is True
    assinatura = cliente.get("/api/assinatura").get_json()["assinatura"]
    assert assinatura["status"] == "ativa"
    assert assinatura["dias_restantes"] == 30
    # Voltou a gerar relatório.
    assert enviar_vendas(cliente).status_code == 200
    # O mesmo aviso de novo não estende o período outra vez.
    repetido = _webhook(cliente, evento)
    assert repetido.get_json()["aplicado"] is False
    assinatura = cliente.get("/api/assinatura").get_json()["assinatura"]
    assert assinatura["dias_restantes"] == 30


def test_webhook_falha_e_cancelamento_pausam_sem_apagar(
        cliente, monkeypatch):
    monkeypatch.setenv("PAGAMENTO_WEBHOOK_SEGREDO", "segredo-teste")
    cadastrar(cliente)
    assert enviar_vendas(cliente).status_code == 200
    import banco
    empresa_id = banco.buscar_usuario_por_email(
        "ana@loja.com.br")["empresa_id"]
    for numero, tipo in enumerate(
            ("pagamento_falhou", "assinatura_cancelada")):
        resposta = _webhook(cliente, {
            "provedor": "exemplo", "evento_id": f"evt-f{numero}",
            "tipo": tipo, "empresa_id": empresa_id})
        assert resposta.get_json()["aplicado"] is True
        assinatura = cliente.get(
            "/api/assinatura").get_json()["assinatura"]
        assert assinatura["status"] == "pausada"
    historico = cliente.get("/api/historico").get_json()["relatorios"]
    assert len(historico) == 1


def test_webhook_assinatura_errada_recusa(cliente, monkeypatch):
    monkeypatch.setenv("PAGAMENTO_WEBHOOK_SEGREDO", "segredo-teste")
    cadastrar(cliente)
    resposta = _webhook(cliente, {
        "provedor": "exemplo", "evento_id": "evt-x",
        "tipo": "pagamento_aprovado", "empresa_id": 1},
        segredo="segredo-errado")
    assert resposta.status_code == 401


# ---------- Empresas anteriores e isolamento ----------

def test_empresa_anterior_as_assinaturas_entra_ativa(cliente):
    # Simula empresa criada antes da tabela de assinaturas existir.
    import banco
    with banco.conectar() as conexao:
        conexao.execute(
            "INSERT INTO empresas (nome, plano, criada_em)"
            " VALUES ('Antiga', 'completo', '2026-01-01T00:00:00+00:00')")
    banco.inicializar()  # migração cria a assinatura como ativa
    assinatura = banco.obter_assinatura(1)
    assert assinatura["status"] == "ativa"
    assert assinatura["origem"] == "anterior_assinatura"
    import assinaturas
    assert assinaturas.acesso_liberado(assinatura) is True


def test_assinatura_pausada_de_uma_empresa_nao_afeta_outra(cliente):
    cadastrar(cliente)
    pausar_assinatura()
    import app as servidor
    outra = servidor.app.test_client()
    resposta = cadastrar(outra, email="bia@outra.com.br")
    assert resposta.status_code == 201
    assert enviar_vendas(outra).status_code == 200
    assert enviar_vendas(cliente).status_code == 402


# ---------- Página de vendas e desktop ----------

def test_pagina_de_vendas_com_precos_e_sem_link_falso():
    vendas = os.path.join(RAIZ, "frontend", "vendas")
    html = open(os.path.join(vendas, "index.html"),
                encoding="utf-8").read()
    for preco in ("R$ 49", "R$ 99", "R$ 149"):
        assert preco in html
    assert "7 dias grátis" in html
    assert "primeiro mês grátis" in html
    for plano in ("lojas", "servicos", "contabilidade", "completo"):
        assert f'data-plano="{plano}"' in html
    js = open(os.path.join(vendas, "vendas.js"), encoding="utf-8").read()
    # Cobrança não ligada: nenhum endereço de pagamento no código.
    assert 'const URL_PAGAMENTO = "";' in js
    assert "http" not in js


def test_desktop_local_serve_tela_e_api(tmp_path, monkeypatch):
    monkeypatch.setenv("AURIMETRICS_DADOS", str(tmp_path / "dados"))
    monkeypatch.delenv("AURIMETRICS_BANCO", raising=False)
    sys.path.insert(0, os.path.join(RAIZ, "desktop"))
    import aurimetrics_desktop
    from werkzeug.test import Client
    cliente_local = Client(aurimetrics_desktop.criar_aplicacao())
    tela = cliente_local.get("/")
    assert tela.status_code == 200
    assert b"Aurimetrics" in tela.data
    saude = cliente_local.get("/api/saude")
    assert saude.status_code == 200
    assert saude.get_json()["status"] == "ok"
    vendas = cliente_local.get("/vendas/index.html")
    assert vendas.status_code == 200
    # Dados fora da pasta do programa, na pasta do usuário.
    assert (tmp_path / "dados" / "aurimetrics.db").exists()


# ---------- Desktop como adicional pago ----------

def test_desktop_adicional_pago_valores_de_referencia(cliente):
    cadastrar(cliente)  # Lojas, R$ 49/mês
    assinatura = cliente.get("/api/assinatura").get_json()["assinatura"]
    # Navegador incluso: sem desktop, total é só o plano.
    assert assinatura["desktop"] == {
        "ativo": False, "implantacao": 297, "adicional_mensal": 29}
    assert assinatura["preco_total_mensal"] == 49


def test_desktop_ativado_no_pagamento_soma_adicional(
        cliente, monkeypatch):
    monkeypatch.setenv("PAGAMENTO_WEBHOOK_SEGREDO", "segredo-teste")
    cadastrar(cliente)
    import banco
    empresa_id = banco.buscar_usuario_por_email(
        "ana@loja.com.br")["empresa_id"]
    resposta = _webhook(cliente, {
        "provedor": "exemplo", "evento_id": "evt-desktop",
        "tipo": "pagamento_aprovado", "empresa_id": empresa_id,
        "desktop": True})
    assert resposta.get_json()["aplicado"] is True
    assinatura = cliente.get("/api/assinatura").get_json()["assinatura"]
    assert assinatura["desktop"]["ativo"] is True
    assert assinatura["preco_total_mensal"] == 49 + 29


def test_precos_desktop_configuraveis_por_ambiente(cliente, monkeypatch):
    monkeypatch.setenv("DESKTOP_IMPLANTACAO", "397")
    monkeypatch.setenv("DESKTOP_ADICIONAL_MENSAL", "39")
    cadastrar(cliente)
    assinatura = cliente.get("/api/assinatura").get_json()["assinatura"]
    assert assinatura["desktop"]["implantacao"] == 397
    assert assinatura["desktop"]["adicional_mensal"] == 39


def test_pagina_de_vendas_desktop_opcional_navegador_incluso():
    html = open(os.path.join(RAIZ, "frontend", "vendas", "index.html"),
                encoding="utf-8").read()
    assert "R$ 297" in html
    assert "R$ 29/mês" in html
    assert "navegador já está incluso" in html
