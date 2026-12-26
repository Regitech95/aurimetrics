"""Testes do reforço de segurança: verificação em duas etapas do
dono (autenticador TOTP + códigos de recuperação de uso único) e
expiração de sessão por inatividade."""

import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))


@pytest.fixture()
def cliente(tmp_path, monkeypatch):
    monkeypatch.setenv("AURIMETRICS_BANCO", str(tmp_path / "teste.db"))
    monkeypatch.delenv("AURIMETRICS_CHAVE_2FA", raising=False)
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("AURIMETRICS_SESSAO_INATIVIDADE_MINUTOS",
                       raising=False)
    import banco
    banco.inicializar()
    import app as servidor
    servidor.app.config["TESTING"] = True
    with servidor.app.test_client() as cliente_teste:
        yield cliente_teste


def cadastrar(cliente, empresa="Empresa Alfa", email="ana@alfa.com.br",
              senha="senha-forte-123", nome="Ana"):
    return cliente.post("/api/cadastro", json={
        "empresa": empresa, "nome": nome, "email": email, "senha": senha,
    })


def entrar(cliente, email="ana@alfa.com.br", senha="senha-forte-123"):
    return cliente.post("/api/login", json={"email": email, "senha": senha})


def sair(cliente):
    csrf = cliente.get("/api/eu").get_json()["csrf"]
    return cliente.post("/api/sair", headers={"X-CSRF-Token": csrf})


def ativar_dois_fatores(cliente, csrf, senha="senha-forte-123"):
    """Ativa e devolve (segredo, codigos_recuperacao)."""
    import seguranca
    inicio = cliente.post(
        "/api/seguranca/dois-fatores/iniciar", json={"senha": senha},
        headers={"X-CSRF-Token": csrf})
    assert inicio.status_code == 200, inicio.get_json()
    segredo = inicio.get_json()["segredo"].replace(" ", "")
    confirmacao = cliente.post(
        "/api/seguranca/dois-fatores/confirmar",
        json={"codigo": seguranca.codigo_atual(segredo)},
        headers={"X-CSRF-Token": csrf})
    assert confirmacao.status_code == 200, confirmacao.get_json()
    return segredo, confirmacao.get_json()["codigos_recuperacao"]


def codigo_novo(segredo):
    """Código do próximo passo: o da ativação não pode ser reutilizado."""
    import time

    import seguranca
    return seguranca.codigo_atual(segredo, time.time() + 30)


# ---------- Ativação ----------

def test_ativar_exige_senha_e_codigo_certo(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    estado = cliente.get("/api/seguranca/dois-fatores").get_json()
    assert estado["ativo"] is False
    assert estado["sessao_inatividade_minutos"] == 60

    errada = cliente.post(
        "/api/seguranca/dois-fatores/iniciar",
        json={"senha": "senha-errada-123"},
        headers={"X-CSRF-Token": csrf})
    assert errada.status_code == 401

    inicio = cliente.post(
        "/api/seguranca/dois-fatores/iniciar",
        json={"senha": "senha-forte-123"},
        headers={"X-CSRF-Token": csrf})
    assert inicio.status_code == 200
    assert inicio.get_json()["endereco_autenticador"].startswith(
        "otpauth://totp/")
    # Pendente ainda não trava o login.
    assert cliente.get(
        "/api/seguranca/dois-fatores").get_json()["pendente"] is True

    codigo_errado = cliente.post(
        "/api/seguranca/dois-fatores/confirmar",
        json={"codigo": "000000"}, headers={"X-CSRF-Token": csrf})
    assert codigo_errado.status_code == 401
    assert cliente.get(
        "/api/seguranca/dois-fatores").get_json()["ativo"] is False


def test_ativacao_entrega_codigos_e_banco_guarda_so_hash(cliente):
    import banco
    import seguranca
    csrf = cadastrar(cliente).get_json()["csrf"]
    _, codigos = ativar_dois_fatores(cliente, csrf)
    assert len(codigos) == seguranca.QUANTIDADE_CODIGOS_RECUPERACAO
    estado = cliente.get("/api/seguranca/dois-fatores").get_json()
    assert estado["ativo"] is True
    assert estado["codigos_recuperacao_restantes"] == len(codigos)
    assert cliente.get("/api/eu").get_json()["seguranca"][
        "dois_fatores_ativo"] is True
    # No banco, nenhum código de recuperação em texto puro.
    with banco.conectar() as conexao:
        guardados = [linha[0] for linha in conexao.execute(
            "SELECT codigo_hash FROM codigos_recuperacao")]
    for codigo in codigos:
        assert codigo not in guardados
        assert seguranca.hash_codigo_recuperacao(codigo) in guardados
    # Ativar de novo sem desativar é recusado.
    de_novo = cliente.post(
        "/api/seguranca/dois-fatores/iniciar",
        json={"senha": "senha-forte-123"},
        headers={"X-CSRF-Token": csrf})
    assert de_novo.status_code == 409


def test_segredo_cifrado_quando_ha_chave(cliente, monkeypatch):
    import banco
    import seguranca
    monkeypatch.setenv("AURIMETRICS_CHAVE_2FA", "chave-de-teste")
    csrf = cadastrar(cliente).get_json()["csrf"]
    segredo, _ = ativar_dois_fatores(cliente, csrf)
    dados = banco.dados_dois_fatores(1, somente_ativo=True)
    assert dados["segredo_guardado"].startswith("v1:")
    assert segredo not in dados["segredo_guardado"]
    assert seguranca.ler_segredo(dados["segredo_guardado"]) == segredo
    # Chave trocada: não lê (falha fechado, sem entregar o segredo).
    monkeypatch.setenv("AURIMETRICS_CHAVE_2FA", "outra-chave")
    assert seguranca.ler_segredo(dados["segredo_guardado"]) is None


# ---------- Login com segunda etapa ----------

def test_login_pede_codigo_e_nao_abre_sessao_antes(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    segredo, _ = ativar_dois_fatores(cliente, csrf)
    sair(cliente)

    resposta = entrar(cliente)
    assert resposta.status_code == 200
    dados = resposta.get_json()
    assert dados["dois_fatores_necessario"] is True
    assert dados["desafio"]
    # Senha certa sozinha não abre a conta.
    assert cliente.get("/api/eu").status_code == 401

    errado = cliente.post("/api/login/dois-fatores", json={
        "desafio": dados["desafio"], "codigo": "000000"})
    assert errado.status_code == 401
    assert cliente.get("/api/eu").status_code == 401

    certo = cliente.post("/api/login/dois-fatores", json={
        "desafio": dados["desafio"], "codigo": codigo_novo(segredo)})
    assert certo.status_code == 200
    assert cliente.get("/api/eu").status_code == 200


def test_codigo_do_autenticador_nao_vale_duas_vezes(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    segredo, _ = ativar_dois_fatores(cliente, csrf)
    sair(cliente)
    codigo = codigo_novo(segredo)

    desafio = entrar(cliente).get_json()["desafio"]
    assert cliente.post("/api/login/dois-fatores", json={
        "desafio": desafio, "codigo": codigo}).status_code == 200
    sair(cliente)

    # Mesmo código, dentro da janela de validade: recusado (replay).
    desafio = entrar(cliente).get_json()["desafio"]
    repetido = cliente.post("/api/login/dois-fatores", json={
        "desafio": desafio, "codigo": codigo})
    assert repetido.status_code == 401
    assert cliente.get("/api/eu").status_code == 401


def test_codigo_de_recuperacao_vale_uma_vez_so(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    _, codigos = ativar_dois_fatores(cliente, csrf)
    sair(cliente)

    desafio = entrar(cliente).get_json()["desafio"]
    resposta = cliente.post("/api/login/dois-fatores", json={
        "desafio": desafio, "codigo": codigos[0].lower()})
    assert resposta.status_code == 200
    assert "Restam 7" in resposta.get_json()["aviso"]
    sair(cliente)

    desafio = entrar(cliente).get_json()["desafio"]
    repetido = cliente.post("/api/login/dois-fatores", json={
        "desafio": desafio, "codigo": codigos[0]})
    assert repetido.status_code == 401
    assert cliente.get("/api/eu").status_code == 401


def test_desafio_expira_e_limita_tentativas(cliente):
    import banco
    csrf = cadastrar(cliente).get_json()["csrf"]
    ativar_dois_fatores(cliente, csrf)
    sair(cliente)

    desafio = entrar(cliente).get_json()["desafio"]
    for _ in range(banco.MAX_TENTATIVAS_DESAFIO):
        resposta = cliente.post("/api/login/dois-fatores", json={
            "desafio": desafio, "codigo": "000000"})
        assert resposta.status_code == 401
    # Desafio esgotado não aceita nem código certo depois.
    resposta = cliente.post("/api/login/dois-fatores", json={
        "desafio": desafio, "codigo": "000000"})
    assert resposta.get_json()["codigo"] == "desafio_expirado"

    # Desafio vencido pelo relógio também não vale.
    desafio = entrar(cliente).get_json()["desafio"]
    vencido = (datetime.now(timezone.utc)
               - timedelta(minutes=banco.DESAFIO_LOGIN_MINUTOS + 1))
    with banco.conectar() as conexao:
        conexao.execute(
            "UPDATE desafios_login SET expira_em = ?",
            (vencido.isoformat(),))
    resposta = cliente.post("/api/login/dois-fatores", json={
        "desafio": desafio, "codigo": "000000"})
    assert resposta.status_code == 401
    assert resposta.get_json()["codigo"] == "desafio_expirado"


def test_senha_errada_nao_gera_desafio(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    ativar_dois_fatores(cliente, csrf)
    sair(cliente)
    resposta = entrar(cliente, senha="senha-errada-123")
    assert resposta.status_code == 401
    assert "desafio" not in resposta.get_json()


# ---------- Desativar, novos códigos, papéis e isolamento ----------

def test_desativar_e_gerar_codigos_novos(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    segredo, codigos = ativar_dois_fatores(cliente, csrf)

    # Sem senha ou sem código, nada muda.
    assert cliente.post(
        "/api/seguranca/dois-fatores/desativar",
        json={"senha": "errada-errada", "codigo": codigo_novo(segredo)},
        headers={"X-CSRF-Token": csrf}).status_code == 401
    assert cliente.post(
        "/api/seguranca/dois-fatores/desativar",
        json={"senha": "senha-forte-123", "codigo": "000000"},
        headers={"X-CSRF-Token": csrf}).status_code == 401

    novos = cliente.post(
        "/api/seguranca/dois-fatores/codigos-recuperacao",
        json={"senha": "senha-forte-123", "codigo": codigo_novo(segredo)},
        headers={"X-CSRF-Token": csrf})
    assert novos.status_code == 200
    codigos_novos = novos.get_json()["codigos_recuperacao"]
    assert codigos_novos != codigos

    sair(cliente)
    # Código antigo morreu junto com a troca.
    desafio = entrar(cliente).get_json()["desafio"]
    assert cliente.post("/api/login/dois-fatores", json={
        "desafio": desafio, "codigo": codigos[0]}).status_code == 401
    # Código novo entra.
    assert cliente.post("/api/login/dois-fatores", json={
        "desafio": desafio, "codigo": codigos_novos[0]}).status_code == 200

    csrf = cliente.get("/api/eu").get_json()["csrf"]
    desativado = cliente.post(
        "/api/seguranca/dois-fatores/desativar",
        json={"senha": "senha-forte-123",
              # Código de recuperação: o do autenticador deste passo
              # já foi usado para gerar os códigos novos (replay).
              "codigo": codigos_novos[1]},
        headers={"X-CSRF-Token": csrf})
    assert desativado.status_code == 200
    sair(cliente)
    # Sem a verificação, a senha volta a bastar.
    resposta = entrar(cliente)
    assert resposta.status_code == 200
    assert "dois_fatores_necessario" not in resposta.get_json()
    assert cliente.get("/api/eu").status_code == 200


def test_membro_nao_mexe_na_seguranca_do_dono(cliente):
    import app as servidor
    csrf = cadastrar(cliente).get_json()["csrf"]
    ativar_dois_fatores(cliente, csrf)
    import banco
    token = banco.criar_convite(1, "membro@alfa.com.br", "membro", 1)
    membro = servidor.app.test_client()
    aceito = membro.post("/api/convites/aceitar", json={
        "token": token, "nome": "Membro",
        "senha": "senha-do-membro-1"})
    assert aceito.status_code == 201, aceito.get_json()
    csrf_membro = aceito.get_json()["csrf"]
    # Membro não ativa/desativa a verificação (é do dono).
    assert membro.post(
        "/api/seguranca/dois-fatores/iniciar",
        json={"senha": "senha-do-membro-1"},
        headers={"X-CSRF-Token": csrf_membro}).status_code == 403
    assert membro.post(
        "/api/seguranca/dois-fatores/desativar",
        json={"senha": "senha-do-membro-1", "codigo": "000000"},
        headers={"X-CSRF-Token": csrf_membro}).status_code == 403
    # E o login do membro não pede código: a verificação é do dono.
    sair(membro)
    resposta = entrar(membro, email="membro@alfa.com.br",
                      senha="senha-do-membro-1")
    assert resposta.status_code == 200
    assert "dois_fatores_necessario" not in resposta.get_json()


def test_ativar_encerra_sessoes_de_outros_aparelhos(cliente):
    import app as servidor
    csrf = cadastrar(cliente).get_json()["csrf"]
    outro_aparelho = servidor.app.test_client()
    assert entrar(outro_aparelho).status_code == 200
    assert outro_aparelho.get("/api/eu").status_code == 200
    ativar_dois_fatores(cliente, csrf)
    # A sessão atual continua; a do outro aparelho caiu.
    assert cliente.get("/api/eu").status_code == 200
    assert outro_aparelho.get("/api/eu").status_code == 401


# ---------- Expiração por inatividade ----------

def test_sessao_expira_por_inatividade_e_uso_renova(cliente):
    import banco
    cadastrar(cliente)
    assert cliente.get("/api/eu").status_code == 200

    def envelhecer(minutos):
        quando = (datetime.now(timezone.utc)
                  - timedelta(minutes=minutos)).isoformat()
        with banco.conectar() as conexao:
            conexao.execute(
                "UPDATE sessoes SET ultima_atividade_em = ?", (quando,))

    # Quase no limite: continua valendo e o uso renova a atividade.
    envelhecer(59)
    assert cliente.get("/api/eu").status_code == 200
    with banco.conectar() as conexao:
        ultima = conexao.execute(
            "SELECT ultima_atividade_em FROM sessoes").fetchone()[0]
    assert ultima > (datetime.now(timezone.utc)
                     - timedelta(minutes=2)).isoformat()

    # Passou do limite sem uso: pede login de novo.
    envelhecer(61)
    assert cliente.get("/api/eu").status_code == 401
    with banco.conectar() as conexao:
        restantes = conexao.execute(
            "SELECT COUNT(*) FROM sessoes").fetchone()[0]
    assert restantes == 0
    # E entrar de novo funciona normalmente.
    assert entrar(cliente).status_code == 200
    assert cliente.get("/api/eu").status_code == 200


def test_inatividade_configuravel_por_ambiente(cliente, monkeypatch):
    import banco
    monkeypatch.setenv("AURIMETRICS_SESSAO_INATIVIDADE_MINUTOS", "5")
    assert banco.minutos_inatividade_sessao() == 5
    monkeypatch.setenv("AURIMETRICS_SESSAO_INATIVIDADE_MINUTOS", "0")
    assert banco.minutos_inatividade_sessao() == 0
    monkeypatch.setenv("AURIMETRICS_SESSAO_INATIVIDADE_MINUTOS", "abc")
    assert banco.minutos_inatividade_sessao() == 60
