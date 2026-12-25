"""Testes de equipe/papéis, recuperação de senha, exportações em
Excel/apresentação e relatório agendado, com banco temporário e o
envio de e-mail substituído por uma caixa de captura."""

import io
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

VENDAS = [
    "Data;Produto;Quantidade;Valor",
    "05/01/2026;Camiseta;2;100,00",
    "10/02/2026;Tênis;1;300,00",
]


@pytest.fixture()
def ambiente(tmp_path, monkeypatch):
    monkeypatch.setenv("AURIMETRICS_BANCO", str(tmp_path / "teste.db"))
    monkeypatch.delenv("SMTP_HOST", raising=False)
    import banco
    banco.inicializar()
    import app as servidor
    import email_envio
    servidor.app.config["TESTING"] = True
    enviados = []

    def capturar(destinatario, assunto, texto, anexo=None):
        enviados.append({"para": destinatario, "assunto": assunto,
                         "texto": texto, "anexo": anexo})
        return True

    monkeypatch.setattr(email_envio, "enviar_email", capturar)
    with servidor.app.test_client() as cliente:
        yield cliente, enviados


def cadastrar(cliente, empresa="Empresa Alfa", email="ana@alfa.com.br",
              senha="senha-forte-123", nome="Ana"):
    return cliente.post("/api/cadastro", json={
        "empresa": empresa, "nome": nome, "email": email, "senha": senha})


def outro_cliente():
    import app as servidor
    return servidor.app.test_client()


def convidar(cliente, csrf, email="bia@alfa.com.br", papel="membro"):
    return cliente.post("/api/equipe/convites",
                        json={"email": email, "papel": papel},
                        headers={"X-CSRF-Token": csrf})


def token_do_email(enviados, trecho):
    texto = enviados[-1]["texto"]
    encontrado = re.search(re.escape(trecho) + r"=([\w\-]+)", texto)
    assert encontrado, texto
    return encontrado.group(1)


def aceitar(cliente, token, nome="Bia", senha="senha-da-bia-123"):
    return cliente.post("/api/convites/aceitar",
                        json={"token": token, "nome": nome, "senha": senha})


def enviar_planilha(cliente, csrf):
    conteudo = ("\n".join(VENDAS)).encode("utf-8")
    return cliente.post(
        "/api/processar",
        data={"planilha": (io.BytesIO(conteudo), "vendas.csv"),
              "modelo": "vendas"},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data")


def equipe_com_membro(ambiente, papel="membro"):
    """Dona Ana + convidada Bia já dentro da empresa. Devolve os dois."""
    cliente, enviados = ambiente
    csrf_ana = cadastrar(cliente).get_json()["csrf"]
    assert convidar(cliente, csrf_ana, papel=papel).status_code == 201
    token = token_do_email(enviados, "?convite")
    bia = outro_cliente()
    resposta = aceitar(bia, token)
    assert resposta.status_code == 201
    return cliente, csrf_ana, bia, resposta.get_json()["csrf"]


# ---------- Equipe e papéis ----------

def test_cadastro_entra_como_dono_e_convite_cria_membro(ambiente):
    cliente, csrf_ana, bia, _csrf_bia = equipe_com_membro(ambiente)
    eu = bia.get("/api/eu").get_json()
    assert eu["usuario"]["papel"] == "membro"
    assert eu["empresa"]["nome"] == "Empresa Alfa"
    equipe = cliente.get("/api/equipe").get_json()
    assert [(m["nome"], m["papel"]) for m in equipe["membros"]] == [
        ("Ana", "dono"), ("Bia", "membro")]
    assert equipe["convites"] == []


def test_convite_uso_unico_e_email_ja_na_empresa(ambiente):
    cliente, enviados = ambiente
    csrf = cadastrar(cliente).get_json()["csrf"]
    # Convidar quem já está na empresa ou papel inválido: recusado.
    assert convidar(cliente, csrf, email="ana@alfa.com.br").status_code == 409
    assert convidar(cliente, csrf, papel="chefao").status_code == 400
    assert convidar(cliente, csrf, email="sem-arroba").status_code == 400
    convidar(cliente, csrf)
    token = token_do_email(enviados, "?convite")
    bia = outro_cliente()
    assert aceitar(bia, token).status_code == 201
    # O mesmo link não serve duas vezes.
    assert aceitar(outro_cliente(), token, nome="Outra").status_code == 400
    assert aceitar(outro_cliente(), "token-inventado").status_code == 400


def test_membro_e_leitor_tem_acesso_limitado(ambiente):
    cliente, csrf_ana, bia, csrf_bia = equipe_com_membro(ambiente)
    # Membro gera dashboard, mas não gerencia equipe nem agendamento.
    assert enviar_planilha(bia, csrf_bia).status_code == 200
    assert convidar(bia, csrf_bia, email="x@x.com.br").status_code == 403
    assert bia.put("/api/agendamento", json={
        "ativo": True, "dia_semana": 0, "hora": "08:00",
        "email_destino": "ana@alfa.com.br"},
        headers={"X-CSRF-Token": csrf_bia}).status_code == 403
    relatorio_id = cliente.get("/api/historico").get_json()["relatorios"][0]["id"]
    # Excluir histórico é só do dono.
    assert bia.delete(f"/api/historico/{relatorio_id}",
                      headers={"X-CSRF-Token": csrf_bia}).status_code == 403
    # Membro não vê os convites pendentes.
    assert "convites" not in bia.get("/api/equipe").get_json()

    # Rebaixa a Bia a leitora: consulta, mas não envia planilha.
    bia_id = bia.get("/api/eu").get_json()["usuario"]["id"]
    assert cliente.patch(f"/api/equipe/{bia_id}", json={"papel": "leitor"},
                         headers={"X-CSRF-Token": csrf_ana}).status_code == 200
    assert bia.get("/api/eu").get_json()["usuario"]["papel"] == "leitor"
    assert enviar_planilha(bia, csrf_bia).status_code == 403
    assert bia.get("/api/historico").status_code == 200
    assert bia.get("/api/alertas").status_code == 200


def test_dono_remove_membro_e_acesso_cai_na_hora(ambiente):
    cliente, csrf_ana, bia, _csrf_bia = equipe_com_membro(ambiente)
    bia_id = bia.get("/api/eu").get_json()["usuario"]["id"]
    assert bia.get("/api/eu").status_code == 200
    assert cliente.delete(f"/api/equipe/{bia_id}",
                          headers={"X-CSRF-Token": csrf_ana}).status_code == 200
    assert bia.get("/api/eu").status_code == 401
    # E não consegue entrar de novo com a senha antiga.
    assert bia.post("/api/login", json={
        "email": "bia@alfa.com.br", "senha": "senha-da-bia-123"}
    ).status_code == 401
    nomes = [m["nome"] for m in cliente.get("/api/equipe").get_json()["membros"]]
    assert nomes == ["Ana"]


def test_empresa_nunca_fica_sem_dono(ambiente):
    cliente, enviados = ambiente
    csrf = cadastrar(cliente).get_json()["csrf"]
    ana_id = cliente.get("/api/eu").get_json()["usuario"]["id"]
    # Nem rebaixar, nem remover a si mesma sendo a única dona.
    assert cliente.patch(f"/api/equipe/{ana_id}", json={"papel": "membro"},
                         headers={"X-CSRF-Token": csrf}).status_code == 409
    assert cliente.delete(f"/api/equipe/{ana_id}",
                          headers={"X-CSRF-Token": csrf}).status_code == 409


def test_equipe_isolada_entre_empresas(ambiente):
    cliente, csrf_ana, bia, _csrf_bia = equipe_com_membro(ambiente)
    bia_id = bia.get("/api/eu").get_json()["usuario"]["id"]
    beta = outro_cliente()
    csrf_beta = cadastrar(beta, empresa="Empresa Beta",
                          email="duda@beta.com.br", nome="Duda").get_json()["csrf"]
    # A dona da Beta não vê nem mexe na equipe da Alfa.
    assert [m["nome"] for m in beta.get("/api/equipe").get_json()["membros"]] == ["Duda"]
    assert beta.patch(f"/api/equipe/{bia_id}", json={"papel": "leitor"},
                      headers={"X-CSRF-Token": csrf_beta}).status_code == 404
    assert beta.delete(f"/api/equipe/{bia_id}",
                       headers={"X-CSRF-Token": csrf_beta}).status_code == 404
    assert bia.get("/api/eu").get_json()["usuario"]["papel"] == "membro"


# ---------- Recuperação de senha ----------

def test_recuperacao_resposta_generica_e_fluxo_completo(ambiente):
    cliente, enviados = ambiente
    cadastrar(cliente)
    # E-mail inexistente: mesma resposta, nenhum e-mail sai.
    inexistente = cliente.post("/api/recuperar-senha",
                               json={"email": "ninguem@x.com.br"})
    assert inexistente.status_code == 200
    assert enviados == []
    existente = cliente.post("/api/recuperar-senha",
                             json={"email": "ana@alfa.com.br"})
    assert existente.status_code == 200
    assert existente.get_json() == inexistente.get_json()
    assert len(enviados) == 1 and enviados[0]["para"] == "ana@alfa.com.br"

    token = token_do_email(enviados, "?recuperar")
    # Token errado e senha curta são recusados sem trocar nada.
    assert cliente.post("/api/redefinir-senha", json={
        "token": "inventado", "senha": "nova-senha-123"}).status_code == 400
    assert cliente.post("/api/redefinir-senha", json={
        "token": token, "senha": "curta"}).status_code == 400
    assert cliente.post("/api/redefinir-senha", json={
        "token": token, "senha": "nova-senha-123"}).status_code == 200
    # Uso único: o mesmo link não troca de novo.
    assert cliente.post("/api/redefinir-senha", json={
        "token": token, "senha": "outra-senha-123"}).status_code == 400
    # Sessão antiga caiu; senha velha não entra, a nova entra.
    assert cliente.get("/api/eu").status_code == 401
    assert cliente.post("/api/login", json={
        "email": "ana@alfa.com.br", "senha": "senha-forte-123"}
    ).status_code == 401
    assert cliente.post("/api/login", json={
        "email": "ana@alfa.com.br", "senha": "nova-senha-123"}
    ).status_code == 200


def test_recuperacao_expira_e_limita_pedidos(ambiente):
    cliente, enviados = ambiente
    cadastrar(cliente)
    import banco
    usuario = banco.buscar_usuario_por_email("ana@alfa.com.br")
    token = banco.criar_recuperacao(usuario["id"])
    # Força a expiração no banco, como se tivesse passado 1 hora.
    with banco.conectar() as conexao:
        conexao.execute(
            "UPDATE recuperacoes_senha SET expira_em = ?",
            ((datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),))
    assert cliente.post("/api/redefinir-senha", json={
        "token": token, "senha": "nova-senha-123"}).status_code == 400
    # No máximo 3 pedidos por hora (o manual acima já conta um):
    # só mais dois e-mails saem, os seguintes são ignorados em silêncio.
    for _ in range(4):
        cliente.post("/api/recuperar-senha", json={"email": "ana@alfa.com.br"})
    assert len(enviados) == 2


# ---------- Exportações ----------

def resultado_vendas(cliente, csrf):
    resposta = enviar_planilha(cliente, csrf)
    assert resposta.status_code == 200
    return resposta.get_json()


def test_exportar_excel_com_abas_e_numeros(ambiente):
    cliente, _enviados = ambiente
    csrf = cadastrar(cliente).get_json()["csrf"]
    dados = resultado_vendas(cliente, csrf)
    resposta = cliente.post("/api/relatorio-excel", json=dados,
                            headers={"X-CSRF-Token": csrf})
    assert resposta.status_code == 200
    assert resposta.data[:2] == b"PK"  # .xlsx é um zip
    from openpyxl import load_workbook
    livro = load_workbook(io.BytesIO(resposta.data))
    assert livro.sheetnames == ["Resumo", "Gráficos", "Detalhes"]
    valores = [celula.value for linha in livro["Resumo"].iter_rows()
               for celula in linha]
    assert "Receita total" in valores
    assert 400.0 in valores  # 100 + 300, como número de verdade
    assert "Comparação com o período anterior" in valores


def test_exportar_apresentacao_com_slides(ambiente):
    cliente, _enviados = ambiente
    csrf = cadastrar(cliente).get_json()["csrf"]
    dados = resultado_vendas(cliente, csrf)
    resposta = cliente.post("/api/relatorio-apresentacao", json=dados,
                            headers={"X-CSRF-Token": csrf})
    assert resposta.status_code == 200
    assert resposta.data[:2] == b"PK"  # .pptx é um zip
    from pptx import Presentation
    apresentacao = Presentation(io.BytesIO(resposta.data))
    # Capa + indicadores + comparação + gráficos + encerramento.
    assert len(apresentacao.slides.__iter__.__self__._sldIdLst) >= 5
    textos = []
    for slide in apresentacao.slides:
        for forma in slide.shapes:
            if forma.has_text_frame:
                textos.append(forma.text_frame.text)
    assert any("Aurimetrics" in t for t in textos)
    assert any("Indicadores principais" in t for t in textos)
    assert any("Receita total" in t for t in textos)


def test_exportacoes_exigem_login_e_dashboard(ambiente):
    cliente, _enviados = ambiente
    assert cliente.post("/api/relatorio-excel", json={}).status_code == 401
    csrf = cadastrar(cliente).get_json()["csrf"]
    assert cliente.post("/api/relatorio-excel", json={},
                        headers={"X-CSRF-Token": csrf}).status_code == 400
    assert cliente.post("/api/relatorio-apresentacao", json={},
                        headers={"X-CSRF-Token": csrf}).status_code == 400


# ---------- Agendamento de relatório ----------

SEGUNDA_9H = datetime(2026, 12, 28, 9, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))


def configurar_agendamento(cliente, csrf, **extra):
    corpo = {"ativo": True, "dia_semana": 0, "hora": "08:00",
             "email_destino": "ana@alfa.com.br", **extra}
    return cliente.put("/api/agendamento", json=corpo,
                       headers={"X-CSRF-Token": csrf})


def test_agendamento_configuracao_e_validacao(ambiente):
    cliente, _enviados = ambiente
    csrf = cadastrar(cliente).get_json()["csrf"]
    padrao = cliente.get("/api/agendamento").get_json()["agendamento"]
    assert padrao["ativo"] is False
    assert configurar_agendamento(cliente, csrf).status_code == 200
    salvo = cliente.get("/api/agendamento").get_json()["agendamento"]
    assert salvo == {"ativo": True, "dia_semana": 0, "hora": "08:00",
                     "email_destino": "ana@alfa.com.br",
                     "ultimo_envio_em": None}
    assert configurar_agendamento(cliente, csrf, dia_semana=7).status_code == 400
    assert configurar_agendamento(cliente, csrf, hora="25:99").status_code == 400
    assert configurar_agendamento(
        cliente, csrf, email_destino="sem-arroba").status_code == 400


def test_agendador_envia_no_dia_e_hora_uma_vez(ambiente):
    cliente, enviados = ambiente
    csrf = cadastrar(cliente).get_json()["csrf"]
    resultado_vendas(cliente, csrf)
    configurar_agendamento(cliente, csrf)
    import agendador
    # Domingo, ou segunda antes da hora: não envia.
    assert agendador.processar_agendamentos(
        agora=SEGUNDA_9H - timedelta(days=1)) == 0
    assert agendador.processar_agendamentos(
        agora=SEGUNDA_9H.replace(hour=7)) == 0
    # Segunda às 9h (agendado para 8h): envia com resumo e PDF anexo.
    assert agendador.processar_agendamentos(agora=SEGUNDA_9H) == 1
    email = enviados[-1]
    assert email["para"] == "ana@alfa.com.br"
    assert "Empresa Alfa" in email["texto"]
    assert "Receita total" in email["texto"]
    nome_anexo, conteudo, tipo = email["anexo"]
    assert nome_anexo.endswith(".pdf") and conteudo.startswith(b"%PDF")
    # Não envia de novo no mesmo dia; na semana seguinte envia outra vez.
    assert agendador.processar_agendamentos(agora=SEGUNDA_9H) == 0
    assert agendador.processar_agendamentos(
        agora=SEGUNDA_9H + timedelta(days=7)) == 1


def test_agendador_sem_smtp_nao_marca_como_enviado(ambiente, monkeypatch):
    cliente, _enviados = ambiente
    csrf = cadastrar(cliente).get_json()["csrf"]
    configurar_agendamento(cliente, csrf)
    import agendador
    # Envio desligado/falhando: nada é marcado, tenta de novo depois.
    assert agendador.processar_agendamentos(
        agora=SEGUNDA_9H, enviar=lambda *a, **k: False) == 0
    salvo = cliente.get("/api/agendamento").get_json()["agendamento"]
    assert salvo["ultimo_envio_em"] is None
    assert agendador.processar_agendamentos(agora=SEGUNDA_9H) == 1
