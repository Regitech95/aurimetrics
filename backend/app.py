"""Servidor do Aurimetrics.

Rotas públicas: saúde e lista de modelos. Todo o resto exige login:
cada usuário pertence a uma empresa e só enxerga os relatórios dela
(multi-tenant). A planilha é processada em memória e descartada; o
histórico guarda apenas o resultado calculado do dashboard.

Sessão: token aleatório em cookie HttpOnly, guardado no banco só como
resumo (hash). Pedidos que alteram dados exigem o cabeçalho
X-CSRF-Token, entregue à tela no login e em /api/eu.

Planos: cada empresa tem um plano (Contabilidade, Lojas, Serviços ou
Completo) e só alcança os módulos e modelos dele — ver planos.py.
Rota de módulo/modelo fora do plano responde 403 claro, sem entregar
dado nenhum; o que já foi gerado fica guardado para quando a empresa
voltar a um plano que inclua o recurso.

Segurança: senha forte obrigatória (senha comum é recusada com
aviso), o dono pode ativar a verificação em duas etapas (código de
aplicativo autenticador + códigos de recuperação de uso único, ver
seguranca.py), a sessão expira por inatividade, qualquer usuário
pode desconectar todos os aparelhos, o dono confere o registro de
acessos (quem e quando) e baixa uma cópia de todos os dados da
empresa. Política de privacidade e termos ficam em
frontend/privacidade/ e frontend/termos/.

Assinatura: conta nova entra em teste grátis de 7 dias (cliente de
site da Skyauri, primeiro mês grátis). Assinatura pausada deixa a
empresa em somente leitura — consulta tudo, não gera nem altera —
sem apagar dado nenhum. A cobrança só liga quando houver plataforma
de pagamento escolhida (ver assinaturas.py); até lá, nada é cobrado.
"""

import hmac
import io
import json
import logging
import os
import re
import sqlite3
import zipfile
from datetime import datetime, timezone

from flask import Flask, Response, jsonify, request
from flask_cors import CORS
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import assinaturas
import banco
import contabilidade
import planos
import seguranca
import email_envio
import google_sheets
from exportacao import gerar_apresentacao, gerar_excel
from modelos import MODELOS, listar_modelos
from processamento import ErroPlanilha, processar
from modelos_prontos import gerar_planilha_modelo, nome_arquivo_modelo
from relatorio import gerar_pdf, gerar_pdf_cliente

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("aurimetrics")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50 MB

# Origens autorizadas a chamar a API, separadas por vírgula no .env.
# Sem configuração, libera só o frontend local de desenvolvimento.
origens = os.environ.get(
    "CORS_ORIGENS", "http://localhost:8080,http://127.0.0.1:8080")
CORS(app, resources={r"/api/*": {
    "origins": [o.strip() for o in origens.split(",")],
    "supports_credentials": True,
}})

EXTENSOES_ACEITAS = {".xlsx", ".xls", ".csv"}
COOKIE_SESSAO = "aurimetrics_sessao"
EMAIL_VALIDO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SENHA_MINIMA = seguranca.SENHA_MINIMA

banco.inicializar()


# ---------- Sessão e proteção das rotas ----------

def _sessao_atual():
    # Sem cache: papel e plano podem mudar entre um pedido e outro
    # (troca de plano, alteração de papel) e precisam valer na hora.
    return banco.buscar_sessao(request.cookies.get(COOKIE_SESSAO, ""))


def exigir_login():
    """Devolve (sessao, None) ou (None, resposta de erro)."""
    sessao = _sessao_atual()
    if sessao is None:
        return None, (jsonify(
            {"erro": "Entre na sua conta para continuar."}), 401)
    return sessao, None


def exigir_papel(sessao, *papeis):
    """Papéis: dono gerencia tudo; membro gera dashboards; leitor consulta."""
    if sessao["papel"] not in papeis:
        return jsonify({"erro": "Seu acesso não permite fazer isso. "
                                "Peça para o dono da empresa."}), 403
    return None


def _resposta_fora_do_plano(sessao, recurso_nome, planos_que_incluem):
    """403 claro para módulo/modelo fora do plano, sem vazar dado."""
    atual = planos.resumo_plano(sessao.get("empresa_plano"))
    nomes = ", ".join(planos.PLANOS[p]["nome"]
                      for p in planos_que_incluem)
    return jsonify({
        "erro": f"{recurso_nome} não faz parte do plano atual da "
                f"empresa ({atual['nome']}). Está incluído em: {nomes}. "
                "O dono pode trocar de plano na tela de planos; "
                "nada do que já foi gerado é apagado.",
        "codigo": "fora_do_plano",
        "plano_atual": atual["id"],
        "planos_que_incluem": planos_que_incluem,
    }), 403


def exigir_modulo(sessao, modulo):
    if planos.plano_tem_modulo(sessao.get("empresa_plano"), modulo):
        return None
    return _resposta_fora_do_plano(
        sessao, planos.MODULOS[modulo]["nome"],
        planos.planos_com_modulo(modulo))


def exigir_modelo(sessao, modelo):
    """Modelo desconhecido não é caso de plano: quem chamou valida."""
    if modelo not in MODELOS:
        return None
    if planos.plano_tem_modelo(sessao.get("empresa_plano"), modelo):
        return None
    return _resposta_fora_do_plano(
        sessao, f"O modelo {MODELOS[modelo]['nome']}",
        planos.planos_com_modelo(modelo))


# Módulos especializados com prefixo de rota próprio: o bloqueio de
# plano vale para todas as rotas do módulo de uma vez.
_MODULO_POR_PREFIXO = (
    ("/api/contabilidade/", "contabilidade_terceirizada"),
    ("/api/comparar-unidades", "comparar_unidades"),
)


# Com a assinatura pausada, a empresa fica em somente leitura:
# consultar continua liberado; gerar/importar/exportar/alterar
# responde 402 claro. Entrar, sair, recuperar senha, trocar de
# plano e assinar continuam funcionando — e nada é apagado.
_ROTAS_LIVRES_ASSINATURA_PAUSADA = (
    "/api/login", "/api/login/dois-fatores", "/api/cadastro",
    "/api/sair", "/api/plano",
    "/api/assinatura/checkout", "/api/recuperar-senha",
    "/api/redefinir-senha", "/api/convites/aceitar",
    "/api/pagamentos/webhook",
)


@app.before_request
def _bloquear_assinatura_pausada():
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    if request.path in _ROTAS_LIVRES_ASSINATURA_PAUSADA:
        return None
    # Proteger a própria conta nunca fica atrás da assinatura.
    if request.path.startswith("/api/seguranca/"):
        return None
    sessao = _sessao_atual()
    if sessao is None:
        return None  # a própria rota responde 401
    assinatura = banco.obter_assinatura(sessao["empresa_id"])
    if assinaturas.acesso_liberado(assinatura):
        return None
    resumo = assinaturas.resumo_assinatura(sessao["empresa_id"])
    return jsonify({
        "erro": "A assinatura da empresa está pausada. Você continua "
                "consultando tudo o que já foi gerado — nada foi "
                "apagado. Para voltar a gerar relatórios, assine o "
                f"plano ({planos.PLANOS[resumo['plano']]['nome']}, "
                f"R$ {resumo['preco_mensal']}/mês) na tela de planos.",
        "codigo": "assinatura_pausada",
        "assinatura": resumo,
    }), 402


@app.before_request
def _bloquear_modulo_fora_do_plano():
    for prefixo, modulo in _MODULO_POR_PREFIXO:
        if request.path.startswith(prefixo):
            sessao = _sessao_atual()
            # Sem sessão, a própria rota responde 401 como sempre.
            if sessao is not None:
                return exigir_modulo(sessao, modulo)
            return None
    return None


def _auditar(sessao, acao, detalhe=""):
    """Auditoria nunca derruba a ação principal."""
    try:
        banco.registrar_auditoria(sessao["empresa_id"], sessao["usuario_id"],
                                  sessao["usuario_nome"], acao, detalhe)
    except Exception:
        logger.exception("Falha ao registrar auditoria (%s)", acao)


def exigir_csrf(sessao):
    """Pedidos que alteram dados precisam do token da sessão."""
    enviado = request.headers.get("X-CSRF-Token", "")
    if not enviado or not hmac.compare_digest(enviado, sessao["csrf"]):
        return jsonify({"erro": "Sessão expirada. Recarregue a página "
                                "e entre de novo."}), 403
    return None


def _resposta_com_sessao(dados, usuario_id, status=200):
    token, csrf = banco.criar_sessao(usuario_id)
    resposta = jsonify({**dados, "csrf": csrf})
    resposta.status_code = status
    resposta.set_cookie(
        COOKIE_SESSAO, token,
        max_age=banco.SESSAO_DIAS * 24 * 3600,
        httponly=True,
        samesite="Lax",
        # Em produção com HTTPS, defina COOKIE_SEGURO=1 no ambiente.
        secure=os.environ.get("COOKIE_SEGURO") == "1",
        path="/",
    )
    return resposta


def _dados_usuario(usuario):
    empresa = {"nome": usuario["empresa_nome"],
               "plano": planos.resumo_plano(usuario.get("empresa_plano"))}
    if usuario.get("empresa_id"):
        empresa["assinatura"] = assinaturas.resumo_assinatura(
            usuario["empresa_id"])
    return {
        "usuario": {"nome": usuario["nome"], "email": usuario["email"],
                    "papel": usuario.get("papel", "dono")},
        "empresa": empresa,
    }


def _texto(dados, campo, minimo, maximo):
    valor = dados.get(campo)
    if not isinstance(valor, str):
        return None
    valor = valor.strip()
    return valor if minimo <= len(valor) <= maximo else None


def _erro_senha_fraca(senha, contexto=()):
    """Resposta 400 se a senha nova for fraca/comum; None se boa."""
    problema = seguranca.validar_senha(senha, contexto)
    if problema:
        return jsonify({"erro": problema}), 400
    return None


def _registrar_acesso(empresa_id, usuario_id, nome, evento):
    """Registro de acesso nunca derruba o login."""
    try:
        banco.registrar_acesso(empresa_id, usuario_id, nome, evento)
    except Exception:
        logger.exception("Falha ao registrar acesso (%s)", evento)


# ---------- Cadastro, login e saída ----------

@app.post("/api/cadastro")
def cadastro():
    dados = request.get_json(silent=True) or {}
    nome_empresa = _texto(dados, "empresa", 2, 120)
    nome_usuario = _texto(dados, "nome", 2, 120)
    email = _texto(dados, "email", 5, 254)
    senha = dados.get("senha")
    plano = dados.get("plano", planos.PLANO_PADRAO)
    if not planos.plano_valido(plano):
        return jsonify({"erro": "Plano inválido. Escolha Contabilidade, "
                                "Lojas, Serviços ou Completo."}), 400
    if not nome_empresa:
        return jsonify({"erro": "Informe o nome da empresa."}), 400
    if not nome_usuario:
        return jsonify({"erro": "Informe o seu nome."}), 400
    if not email or not EMAIL_VALIDO.match(email):
        return jsonify({"erro": "Informe um e-mail válido."}), 400
    erro_senha = _erro_senha_fraca(
        senha, (email, nome_usuario, nome_empresa))
    if erro_senha:
        return erro_senha
    # Cliente de site da Skyauri entra com o primeiro mês grátis.
    # Se CODIGO_CLIENTE_SITE estiver definido no ambiente, o código
    # precisa conferir; sem código configurado, vale a marcação.
    cliente_site = dados.get("cliente_site") is True
    codigo_esperado = os.environ.get("CODIGO_CLIENTE_SITE", "")
    if cliente_site and codigo_esperado and \
            dados.get("codigo_cliente_site") != codigo_esperado:
        return jsonify({"erro": "Código de cliente de site inválido. "
                                "Confira o código ou crie a conta sem "
                                "ele para o teste grátis de 7 dias."}), 400
    email = email.lower()
    if banco.buscar_usuario_por_email(email, somente_ativos=False):
        return jsonify({"erro": "Já existe uma conta com esse e-mail. "
                                "Entre com ele ou use outro e-mail."}), 409
    try:
        empresa_id, usuario_id = banco.criar_empresa_e_usuario(
            nome_empresa, nome_usuario, email,
            generate_password_hash(senha, method="scrypt"), plano=plano,
            dias_gratis=(planos.PRIMEIRO_MES_GRATIS_DIAS if cliente_site
                         else planos.TESTE_GRATIS_DIAS),
            origem="cliente_site" if cliente_site else "cadastro")
    except sqlite3.IntegrityError:
        return jsonify({"erro": "Já existe uma conta com esse e-mail. "
                                "Entre com ele ou use outro e-mail."}), 409
    except Exception:
        logger.exception("Falha inesperada no cadastro")
        return jsonify({"erro": "Algo deu errado no cadastro. "
                                "Tente novamente."}), 500
    _registrar_acesso(empresa_id, usuario_id, nome_usuario, "cadastro")
    logger.info("Nova empresa cadastrada: %s", nome_empresa)
    return _resposta_com_sessao(
        _dados_usuario({"nome": nome_usuario, "email": email,
                        "empresa_id": empresa_id,
                        "empresa_nome": nome_empresa,
                        "empresa_plano": plano}),
        usuario_id, status=201)


@app.post("/api/login")
def login():
    dados = request.get_json(silent=True) or {}
    email = _texto(dados, "email", 5, 254)
    senha = dados.get("senha")
    if not email or not isinstance(senha, str) or not senha:
        return jsonify({"erro": "Informe e-mail e senha."}), 400
    email = email.lower()
    if banco.login_bloqueado(email):
        return jsonify({"erro": "Muitas tentativas seguidas. Aguarde "
                                "alguns minutos e tente de novo."}), 429
    usuario = banco.buscar_usuario_por_email(email)
    # Mesma resposta para e-mail inexistente e senha errada: não
    # entregamos quais e-mails têm conta no sistema.
    if usuario is None or not check_password_hash(usuario["senha_hash"], senha):
        banco.registrar_tentativa_login(email)
        return jsonify({"erro": "E-mail ou senha incorretos."}), 401
    if banco.dois_fatores_ativo(usuario["id"]):
        # Senha certa não basta: falta o código do autenticador (ou
        # um código de recuperação). Nenhuma sessão abre ainda.
        desafio = banco.criar_desafio_login(usuario["id"])
        return jsonify({
            "dois_fatores_necessario": True,
            "desafio": desafio,
            "mensagem": "Senha conferida. Agora informe o código de "
                        "6 dígitos do seu aplicativo autenticador — "
                        "ou um código de recuperação.",
        })
    banco.limpar_tentativas_login(email)
    _registrar_acesso(usuario["empresa_id"], usuario["id"],
                      usuario["nome"], "login")
    return _resposta_com_sessao(_dados_usuario(usuario), usuario["id"])


def _conferir_codigo_dois_fatores(usuario_id, codigo):
    """Confere código do autenticador ou de recuperação.

    Devolve ("autenticador", None), ("recuperacao", restantes) ou
    (None, None). Código do autenticador já usado não vale de novo;
    código de recuperação é consumido na conferência.
    """
    if not isinstance(codigo, str) or not codigo.strip():
        return None, None
    dados = banco.dados_dois_fatores(usuario_id, somente_ativo=True)
    if dados is None:
        return None, None
    segredo = seguranca.ler_segredo(dados["segredo_guardado"])
    if segredo:
        contador = seguranca.conferir_codigo(segredo, codigo)
        if contador is not None:
            if banco.registrar_contador_totp(usuario_id, contador):
                return "autenticador", None
            return None, None
    restantes = banco.usar_codigo_recuperacao(
        usuario_id, seguranca.hash_codigo_recuperacao(codigo))
    if restantes is not None:
        return "recuperacao", restantes
    return None, None


@app.post("/api/login/dois-fatores")
def login_dois_fatores():
    """Segunda etapa do login: código do autenticador ou recuperação."""
    dados = request.get_json(silent=True) or {}
    desafio = dados.get("desafio")
    codigo = dados.get("codigo")
    usuario = banco.buscar_desafio_login(desafio)
    if usuario is None:
        return jsonify({"erro": "Esse pedido de entrada expirou. "
                                "Entre de novo com e-mail e senha.",
                        "codigo": "desafio_expirado"}), 401
    if banco.login_bloqueado(usuario["email"]):
        banco.concluir_desafio_login(desafio)
        return jsonify({"erro": "Muitas tentativas seguidas. Aguarde "
                                "alguns minutos e tente de novo."}), 429
    tipo, restantes = _conferir_codigo_dois_fatores(usuario["id"], codigo)
    if tipo is None:
        banco.registrar_tentativa_login(usuario["email"])
        tentativas = banco.registrar_falha_desafio(desafio)
        if tentativas >= banco.MAX_TENTATIVAS_DESAFIO:
            return jsonify({"erro": "Código incorreto várias vezes. "
                                    "Entre de novo com e-mail e senha.",
                            "codigo": "desafio_expirado"}), 401
        return jsonify({"erro": "Código incorreto. Confira o código "
                                "atual do aplicativo autenticador ou "
                                "use um código de recuperação."}), 401
    banco.concluir_desafio_login(desafio)
    banco.limpar_tentativas_login(usuario["email"])
    resposta_dados = _dados_usuario(usuario)
    if tipo == "recuperacao":
        resposta_dados["aviso"] = (
            "Você entrou com um código de recuperação, que não vale "
            f"mais. Restam {restantes}. Gere códigos novos no painel "
            "de segurança quando puder.")
        try:
            banco.registrar_auditoria(
                usuario["empresa_id"], usuario["id"], usuario["nome"],
                "codigo_recuperacao_usado",
                f"restam {restantes}")
        except Exception:
            logger.exception("Falha ao registrar auditoria (recuperação)")
    _registrar_acesso(usuario["empresa_id"], usuario["id"],
                      usuario["nome"], "login_dois_fatores")
    return _resposta_com_sessao(resposta_dados, usuario["id"])


# ---------- Segurança da conta (verificação em duas etapas) ----------

def _exigir_senha_atual(sessao, dados):
    """Senha atual conferida, para mexer na própria segurança."""
    senha = dados.get("senha")
    usuario = banco.buscar_usuario_por_email(sessao["email"])
    if (usuario is None or not isinstance(senha, str) or not senha
            or not check_password_hash(usuario["senha_hash"], senha)):
        return jsonify({"erro": "Confira a sua senha atual para "
                                "continuar."}), 401
    return None


def _exigir_dono_com_senha(sessao, dados):
    """Dono + senha atual conferida."""
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    return _exigir_senha_atual(sessao, dados)


@app.get("/api/seguranca/dois-fatores")
def seguranca_estado():
    sessao, erro = exigir_login()
    if erro:
        return erro
    estado = banco.estado_dois_fatores(sessao["usuario_id"])
    return jsonify({
        **estado,
        "sou_dono": sessao["papel"] == "dono",
        "sessao_inatividade_minutos":
            banco.minutos_inatividade_sessao(),
    })


@app.post("/api/seguranca/dois-fatores/iniciar")
def seguranca_iniciar():
    """Gera o segredo pendente para cadastrar no autenticador."""
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    dados = request.get_json(silent=True) or {}
    erro_senha = _exigir_dono_com_senha(sessao, dados)
    if erro_senha:
        return erro_senha
    segredo = seguranca.gerar_segredo()
    if not banco.iniciar_dois_fatores(
            sessao["usuario_id"], seguranca.guardar_segredo(segredo)):
        return jsonify({"erro": "A verificação em duas etapas já "
                                "está ativa. Para trocar de aparelho, "
                                "desative e ative de novo."}), 409
    return jsonify({
        "segredo": seguranca.segredo_formatado(segredo),
        "endereco_autenticador": seguranca.endereco_autenticador(
            segredo, sessao["email"]),
        "mensagem": "Cadastre a chave no seu aplicativo autenticador "
                    "(Google Authenticator, Microsoft Authenticator "
                    "ou similar) e confirme com o código de 6 "
                    "dígitos que ele mostrar. A chave aparece só "
                    "agora — não compartilhe com ninguém.",
    })


@app.post("/api/seguranca/dois-fatores/confirmar")
def seguranca_confirmar():
    """Confirma o código do autenticador e ativa a verificação."""
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    pendente = banco.dados_dois_fatores(sessao["usuario_id"])
    if pendente is None or pendente["ativo"]:
        return jsonify({"erro": "Nenhuma ativação em andamento. "
                                "Comece de novo pelo botão de ativar."}), 409
    segredo = seguranca.ler_segredo(pendente["segredo_guardado"])
    contador = (seguranca.conferir_codigo(segredo, dados.get("codigo"))
                if segredo else None)
    if contador is None:
        return jsonify({"erro": "Código incorreto. Confira o código "
                                "atual do aplicativo e tente de novo."}), 401
    codigos = seguranca.gerar_codigos_recuperacao()
    if not banco.confirmar_dois_fatores(
            sessao["usuario_id"], contador,
            [seguranca.hash_codigo_recuperacao(c) for c in codigos]):
        return jsonify({"erro": "Nenhuma ativação em andamento. "
                                "Comece de novo pelo botão de ativar."}), 409
    banco.encerrar_outras_sessoes(
        sessao["usuario_id"], request.cookies.get(COOKIE_SESSAO, ""))
    _auditar(sessao, "dois_fatores_ativado")
    return jsonify({
        "ok": True,
        "codigos_recuperacao": codigos,
        "mensagem": "Verificação em duas etapas ativada. Guarde os "
                    "códigos de recuperação num lugar seguro: cada um "
                    "vale uma única vez, para entrar se perder o "
                    "celular. Eles aparecem só agora. Sessões abertas "
                    "em outros aparelhos foram encerradas.",
    })


@app.post("/api/seguranca/dois-fatores/codigos-recuperacao")
def seguranca_novos_codigos():
    """Gera códigos de recuperação novos; os antigos deixam de valer."""
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    dados = request.get_json(silent=True) or {}
    erro_senha = _exigir_dono_com_senha(sessao, dados)
    if erro_senha:
        return erro_senha
    if not banco.dois_fatores_ativo(sessao["usuario_id"]):
        return jsonify({"erro": "A verificação em duas etapas não "
                                "está ativa."}), 409
    tipo, _ = _conferir_codigo_dois_fatores(
        sessao["usuario_id"], dados.get("codigo"))
    if tipo is None:
        return jsonify({"erro": "Código incorreto. Informe o código "
                                "atual do aplicativo autenticador."}), 401
    codigos = seguranca.gerar_codigos_recuperacao()
    banco.substituir_codigos_recuperacao(
        sessao["usuario_id"],
        [seguranca.hash_codigo_recuperacao(c) for c in codigos])
    _auditar(sessao, "codigos_recuperacao_gerados")
    return jsonify({
        "ok": True,
        "codigos_recuperacao": codigos,
        "mensagem": "Códigos novos gerados; os antigos não valem "
                    "mais. Guarde estes num lugar seguro — eles "
                    "aparecem só agora.",
    })


@app.post("/api/seguranca/dois-fatores/desativar")
def seguranca_desativar():
    """Desativa a verificação: pede senha atual e um código válido."""
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    dados = request.get_json(silent=True) or {}
    erro_senha = _exigir_dono_com_senha(sessao, dados)
    if erro_senha:
        return erro_senha
    if not banco.dois_fatores_ativo(sessao["usuario_id"]):
        return jsonify({"erro": "A verificação em duas etapas não "
                                "está ativa."}), 409
    tipo, _ = _conferir_codigo_dois_fatores(
        sessao["usuario_id"], dados.get("codigo"))
    if tipo is None:
        return jsonify({"erro": "Código incorreto. Informe o código "
                                "atual do aplicativo autenticador ou "
                                "um código de recuperação."}), 401
    banco.desativar_dois_fatores(sessao["usuario_id"])
    banco.encerrar_outras_sessoes(
        sessao["usuario_id"], request.cookies.get(COOKIE_SESSAO, ""))
    _auditar(sessao, "dois_fatores_desativado")
    return jsonify({"ok": True, "mensagem":
                    "Verificação em duas etapas desativada. Sessões "
                    "abertas em outros aparelhos foram encerradas."})


@app.get("/api/seguranca/acessos")
def seguranca_acessos():
    """Registro de acessos da empresa (quem e quando), só o dono."""
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    return jsonify({"acessos": banco.listar_acessos(
        sessao["empresa_id"])})


@app.post("/api/seguranca/desconectar-todos")
def seguranca_desconectar_todos():
    """Encerra todas as sessões do usuário, inclusive esta.

    Pede a senha atual: é a saída de emergência para aparelho
    perdido ou acesso estranho. Depois é entrar de novo.
    """
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    dados = request.get_json(silent=True) or {}
    erro_senha = _exigir_senha_atual(sessao, dados)
    if erro_senha:
        return erro_senha
    _auditar(sessao, "desconectou_todos_aparelhos")
    encerradas = banco.encerrar_todas_sessoes(sessao["usuario_id"])
    resposta = jsonify({
        "ok": True,
        "sessoes_encerradas": encerradas,
        "mensagem": "Todos os aparelhos foram desconectados. "
                    "Entre de novo com e-mail e senha."})
    resposta.delete_cookie(COOKIE_SESSAO, path="/")
    return resposta


@app.post("/api/seguranca/exportar-dados")
def seguranca_exportar_dados():
    """Baixa uma cópia de todos os dados da empresa (só o dono).

    Arquivo .zip com um JSON por área. Segredos não vão: nada de
    resumo de senha, token de sessão/convite/recuperação, segredo
    ou códigos da verificação em duas etapas.
    """
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    dados = request.get_json(silent=True) or {}
    erro_senha = _exigir_dono_com_senha(sessao, dados)
    if erro_senha:
        return erro_senha
    exportacao = banco.exportar_dados_empresa(sessao["empresa_id"])
    if exportacao is None:
        return jsonify({"erro": "Empresa não encontrada."}), 404
    gerado_em = datetime.now(timezone.utc).isoformat()
    contagens = {}
    for nome, valor in exportacao.items():
        if isinstance(valor, list):
            contagens[nome] = len(valor)
        elif nome == "contabilidade":
            contagens[nome] = sum(len(v) for v in valor.values())
        else:
            contagens[nome] = 1
    manifesto = (
        "Cópia dos dados da sua empresa no Aurimetrics\n"
        f"Gerada em: {gerado_em}\n"
        f"Empresa: {exportacao['empresa']['nome']}\n\n"
        "Um arquivo JSON por área: empresa, assinatura, usuários, "
        "convites pendentes, relatórios (resultado calculado; a "
        "planilha original não é guardada), metas, agendamento, "
        "auditoria, acessos e contabilidade terceirizada.\n\n"
        "Por segurança, esta cópia NÃO contém senhas, resumos de "
        "senha, tokens de sessão/convite/recuperação, nem o segredo "
        "ou os códigos da verificação em duas etapas.\n\n"
        "Guarde este arquivo num lugar seguro: ele tem os dados da "
        "empresa reunidos.\n"
    )
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w", zipfile.ZIP_DEFLATED) as pacote:
        pacote.writestr("LEIA-ME.txt", manifesto)
        pacote.writestr("manifesto.json", json.dumps(
            {"gerado_em": gerado_em, "empresa": exportacao["empresa"],
             "quantidades": contagens},
            ensure_ascii=False, indent=2))
        for nome, valor in exportacao.items():
            pacote.writestr(
                f"{nome}.json",
                json.dumps(valor, ensure_ascii=False, indent=2))
    _auditar(sessao, "dados_exportados",
             f"{contagens.get('relatorios', 0)} relatórios")
    return Response(memoria.getvalue(), mimetype="application/zip",
                    headers={"Content-Disposition":
                             "attachment; filename="
                             "aurimetrics-dados-da-empresa.zip"})


@app.post("/api/sair")
def sair():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    banco.encerrar_sessao(request.cookies.get(COOKIE_SESSAO, ""))
    resposta = jsonify({"ok": True})
    resposta.delete_cookie(COOKIE_SESSAO, path="/")
    return resposta


@app.get("/api/eu")
def eu():
    sessao, erro = exigir_login()
    if erro:
        return erro
    return jsonify({
        "usuario": {"id": sessao["usuario_id"],
                    "nome": sessao["usuario_nome"],
                    "email": sessao["email"], "papel": sessao["papel"]},
        "empresa": {"nome": sessao["empresa_nome"],
                    "plano": planos.resumo_plano(
                        sessao.get("empresa_plano")),
                    "assinatura": assinaturas.resumo_assinatura(
                        sessao["empresa_id"])},
        "seguranca": {
            "dois_fatores_ativo": banco.dois_fatores_ativo(
                sessao["usuario_id"]),
            "sessao_inatividade_minutos":
                banco.minutos_inatividade_sessao(),
        },
        "csrf": sessao["csrf"],
    })


# ---------- Rotas públicas ----------

@app.get("/api/saude")
def saude():
    return jsonify({"status": "ok", "servico": "aurimetrics"})


@app.get("/api/modelos")
def modelos():
    """Sem login, vitrine com todos os modelos. Com login, só os
    modelos do plano da empresa."""
    todos = listar_modelos()
    sessao = _sessao_atual()
    if sessao is None:
        return jsonify({"modelos": todos})
    liberados = planos.modelos_do_plano(sessao.get("empresa_plano"))
    return jsonify({
        "modelos": [m for m in todos if m["id"] in liberados],
        "plano": planos.resumo_plano(sessao.get("empresa_plano")),
    })


# ---------- Planos e módulos ----------

@app.get("/api/planos")
def catalogo_planos():
    """Catálogo de planos (público, para a tela de cadastro) e, com
    login, o plano atual da empresa."""
    sessao = _sessao_atual()
    return jsonify({
        "planos": planos.listar_planos(
            {modelo_id: modelo["nome"]
             for modelo_id, modelo in MODELOS.items()}),
        "atual": (planos.resumo_plano(sessao.get("empresa_plano"))
                  if sessao else None),
    })


@app.put("/api/plano")
def trocar_plano():
    """Dono troca o plano da empresa. Sem cobrança por enquanto —
    assinatura é etapa de lançamento. Nada é apagado na troca."""
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    novo_plano = (request.get_json(silent=True) or {}).get("plano")
    if not planos.plano_valido(novo_plano):
        return jsonify({"erro": "Plano inválido. Escolha Contabilidade, "
                                "Lojas, Serviços ou Completo."}), 400
    anterior = planos.normalizar(sessao.get("empresa_plano"))
    if novo_plano != anterior:
        banco.definir_plano_empresa(sessao["empresa_id"], novo_plano)
        _auditar(sessao, "plano_alterado",
                 f"{planos.PLANOS[anterior]['nome']} → "
                 f"{planos.PLANOS[novo_plano]['nome']}")
    return jsonify({"plano": planos.resumo_plano(novo_plano),
                    "assinatura": assinaturas.resumo_assinatura(
                        sessao["empresa_id"])})


@app.get("/api/assinatura")
def minha_assinatura():
    """Status da assinatura da empresa: teste, ativa ou pausada."""
    sessao, erro = exigir_login()
    if erro:
        return erro
    return jsonify({"assinatura": assinaturas.resumo_assinatura(
        sessao["empresa_id"])})


@app.post("/api/assinatura/checkout")
def assinar():
    """Começa a assinatura paga na plataforma de pagamento.

    Enquanto a cobrança não estiver ligada (sem plataforma
    escolhida), responde 503 claro — nenhum link falso é entregue e
    nada é cobrado.
    """
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    plano = dados.get(
        "plano", planos.normalizar(sessao.get("empresa_plano")))
    desktop = dados.get("desktop") is True
    if not planos.plano_valido(plano):
        return jsonify({"erro": "Plano inválido. Escolha Contabilidade, "
                                "Lojas, Serviços ou Completo."}), 400
    try:
        url = assinaturas.iniciar_checkout(
            sessao["empresa_id"], plano, sessao["email"],
            desktop=desktop)
    except assinaturas.PagamentoNaoLigado as exc:
        return jsonify({"erro": str(exc),
                        "codigo": "pagamento_nao_ligado",
                        "assinatura": assinaturas.resumo_assinatura(
                            sessao["empresa_id"])}), 503
    return jsonify({"url_pagamento": url})


@app.post("/api/pagamentos/webhook")
def webhook_pagamento():
    """Aviso da plataforma de pagamento (pagou, falhou, cancelou).

    Só aceita aviso assinado com o segredo do ambiente; sem segredo
    configurado, nada é processado.
    """
    corpo = request.get_data(cache=True) or b""
    if not assinaturas.assinatura_webhook_valida(
            corpo, request.headers.get("X-Assinatura-Webhook", "")):
        return jsonify({"erro": "Aviso não autorizado."}), 401
    evento = request.get_json(silent=True) or {}
    aplicado, detalhe = assinaturas.processar_evento(evento)
    if aplicado:
        logger.info("Evento de assinatura aplicado: %s", detalhe)
    return jsonify({"ok": True, "aplicado": aplicado,
                    "detalhe": detalhe})


# ---------- Dashboard, histórico e alertas ----------

@app.post("/api/processar")
def processar_planilha():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono", "membro")
    if erro_papel:
        return erro_papel

    arquivo = request.files.get("planilha")
    modelo = request.form.get("modelo", "vendas")
    erro_plano = exigir_modelo(sessao, modelo)
    if erro_plano:
        return erro_plano
    unidade = (request.form.get("unidade") or "").strip()[:80]

    if arquivo is None or not arquivo.filename:
        return jsonify({"erro": "Envie a planilha no campo 'planilha'."}), 400

    nome_seguro = secure_filename(arquivo.filename)
    extensao = os.path.splitext(nome_seguro)[1].lower()
    if extensao not in EXTENSOES_ACEITAS:
        return jsonify({"erro": "Formato não suportado. Envie um arquivo .xlsx ou .csv."}), 400

    try:
        resultado = processar(arquivo.read(), nome_seguro, modelo)
    except ErroPlanilha as erro_planilha:
        return jsonify({"erro": str(erro_planilha)}), 422
    except Exception:
        logger.exception("Falha inesperada ao processar planilha")
        return jsonify({"erro": "Algo deu errado ao processar a planilha. Tente novamente."}), 500

    # Guarda no histórico da empresa só o resultado calculado.
    try:
        resultado["relatorio_id"] = banco.salvar_relatorio(
            sessao["empresa_id"], sessao["usuario_id"], nome_seguro,
            resultado, unidade=unidade)
        resultado["unidade"] = unidade
        _auditar(sessao, "relatorio_gerado",
                 f"{resultado['modelo_nome']} · {nome_seguro}"
                 + (f" · unidade {unidade}" if unidade else ""))
    except Exception:
        # O dashboard já foi calculado: entregar mesmo se o histórico
        # falhar, avisando na tela que não ficou salvo.
        logger.exception("Falha ao salvar relatório no histórico")
        resultado["relatorio_id"] = None
        resultado["aviso_historico"] = (
            "O dashboard foi gerado, mas não consegui salvar no histórico.")
    return jsonify(resultado)


@app.get("/api/historico")
def historico():
    sessao, erro = exigir_login()
    if erro:
        return erro
    liberados = planos.modelos_do_plano(sessao.get("empresa_plano"))
    return jsonify({"relatorios": [
        r for r in banco.listar_relatorios(sessao["empresa_id"])
        if r["modelo"] in liberados]})


@app.get("/api/historico/<int:relatorio_id>")
def historico_detalhe(relatorio_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    registro = banco.buscar_relatorio(sessao["empresa_id"], relatorio_id)
    if registro is None:
        # 404 também quando o relatório é de outra empresa: não
        # confirmamos a existência de dado alheio.
        return jsonify({"erro": "Relatório não encontrado."}), 404
    erro_plano = exigir_modelo(sessao, registro["modelo"])
    if erro_plano:
        return erro_plano
    resultado = registro["resultado"]
    resultado["relatorio_id"] = registro["id"]
    resultado["nome_arquivo"] = registro["nome_arquivo"]
    resultado["criado_em"] = registro["criado_em"]
    return jsonify(resultado)


@app.delete("/api/historico/<int:relatorio_id>")
def historico_excluir(relatorio_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    registro = banco.buscar_relatorio(sessao["empresa_id"], relatorio_id)
    if registro is None:
        return jsonify({"erro": "Relatório não encontrado."}), 404
    erro_plano = exigir_modelo(sessao, registro["modelo"])
    if erro_plano:
        return erro_plano
    if not banco.excluir_relatorio(sessao["empresa_id"], relatorio_id):
        return jsonify({"erro": "Relatório não encontrado."}), 404
    _auditar(sessao, "relatorio_excluido", f"relatório {relatorio_id}")
    return jsonify({"ok": True})


@app.get("/api/alertas")
def alertas():
    """Alertas do relatório mais recente de cada modelo da empresa."""
    sessao, erro = exigir_login()
    if erro:
        return erro
    liberados = planos.modelos_do_plano(sessao.get("empresa_plano"))
    painel = []
    for registro in banco.ultimos_relatorios_por_modelo(sessao["empresa_id"]):
        if registro["modelo"] not in liberados:
            continue
        for alerta in registro["resultado"].get("alertas", []):
            painel.append({**alerta,
                           "modelo": registro["modelo"],
                           "modelo_nome": registro["modelo_nome"],
                           "relatorio_id": registro["id"],
                           "gerado_em": registro["criado_em"]})
    ordem = {"critico": 0, "atencao": 1, "info": 2}
    painel.sort(key=lambda a: ordem.get(a["nivel"], 3))
    return jsonify({"alertas": painel})


@app.post("/api/relatorio-pdf")
def relatorio_pdf():
    """Gera o PDF de reunião a partir do resultado já calculado na tela."""
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    resultado = request.get_json(silent=True)
    if not isinstance(resultado, dict) or not resultado.get("kpis"):
        return jsonify({"erro": "Gere o dashboard antes de baixar o relatório."}), 400
    erro_plano = exigir_modelo(sessao, resultado.get("modelo"))
    if erro_plano:
        return erro_plano
    try:
        pdf = gerar_pdf(resultado)
    except Exception:
        logger.exception("Falha inesperada ao gerar relatório em PDF")
        return jsonify({"erro": "Algo deu errado ao gerar o PDF. Tente novamente."}), 500
    return Response(pdf, mimetype="application/pdf", headers={
        "Content-Disposition": "attachment; filename=relatorio-aurimetrics.pdf",
    })


# ---------- Equipe: convites e papéis (só o dono gerencia) ----------

@app.get("/api/equipe")
def equipe():
    sessao, erro = exigir_login()
    if erro:
        return erro
    dados = {"membros": banco.listar_membros(sessao["empresa_id"]),
             "meu_id": sessao["usuario_id"], "meu_papel": sessao["papel"]}
    if sessao["papel"] == "dono":
        dados["convites"] = banco.listar_convites_pendentes(
            sessao["empresa_id"])
    return jsonify(dados)


@app.post("/api/equipe/convites")
def convidar():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    email = _texto(dados, "email", 5, 254)
    papel = dados.get("papel", "membro")
    if not email or not EMAIL_VALIDO.match(email):
        return jsonify({"erro": "Informe um e-mail válido para o convite."}), 400
    if papel not in banco.PAPEIS:
        return jsonify({"erro": "Papel inválido. Use dono, membro ou leitor."}), 400
    email = email.lower()
    existente = banco.buscar_usuario_por_email(email)
    if existente and existente["empresa_id"] == sessao["empresa_id"]:
        return jsonify({"erro": "Essa pessoa já faz parte da empresa."}), 409
    if existente:
        return jsonify({"erro": "Esse e-mail já tem conta em outra empresa."}), 409
    token = banco.criar_convite(sessao["empresa_id"], email, papel,
                                sessao["usuario_id"])
    enviado = email_envio.enviar_convite(email, sessao["empresa_nome"],
                                         papel, token)
    _auditar(sessao, "convite_criado", f"{email} · papel {papel}")
    logger.info("Convite criado para a empresa %s (papel %s, e-mail %s).",
                sessao["empresa_id"], papel,
                "enviado" if enviado else "não enviado")
    return jsonify({"ok": True, "email_enviado": enviado}), 201


@app.delete("/api/equipe/convites/<int:convite_id>")
def cancelar_convite(convite_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    if not banco.cancelar_convite(sessao["empresa_id"], convite_id):
        return jsonify({"erro": "Convite não encontrado."}), 404
    _auditar(sessao, "convite_cancelado", f"convite {convite_id}")
    return jsonify({"ok": True})


@app.post("/api/convites/aceitar")
def aceitar_convite():
    """Público: quem recebeu o link cria a senha e entra na empresa."""
    dados = request.get_json(silent=True) or {}
    token = dados.get("token")
    nome = _texto(dados, "nome", 2, 120)
    senha = dados.get("senha")
    if not isinstance(token, str) or not token:
        return jsonify({"erro": "Link de convite inválido."}), 400
    if not nome:
        return jsonify({"erro": "Informe o seu nome."}), 400
    erro_senha = _erro_senha_fraca(senha, (nome,))
    if erro_senha:
        return erro_senha
    try:
        aceito = banco.aceitar_convite(
            token, nome, generate_password_hash(senha, method="scrypt"))
    except ValueError:
        return jsonify({"erro": "Esse e-mail já tem uma conta ativa. "
                                "Entre com ele."}), 409
    except Exception:
        logger.exception("Falha inesperada ao aceitar convite")
        return jsonify({"erro": "Algo deu errado. Tente novamente."}), 500
    if aceito is None:
        return jsonify({"erro": "Convite inválido, expirado ou já usado. "
                                "Peça um novo convite ao dono da empresa."}), 400
    (usuario_id, empresa_id, empresa_nome, email, papel,
     empresa_plano) = aceito
    try:
        banco.registrar_auditoria(empresa_id, usuario_id, nome,
                                  "convite_aceito", f"{email} · papel {papel}")
    except Exception:
        logger.exception("Falha ao registrar auditoria (convite aceito)")
    _registrar_acesso(empresa_id, usuario_id, nome, "convite_aceito")
    return _resposta_com_sessao(
        _dados_usuario({"nome": nome, "email": email, "papel": papel,
                        "empresa_nome": empresa_nome,
                        "empresa_plano": empresa_plano}),
        usuario_id, status=201)


@app.patch("/api/equipe/<int:usuario_id>")
def alterar_papel_membro(usuario_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    papel = (request.get_json(silent=True) or {}).get("papel")
    if papel not in banco.PAPEIS:
        return jsonify({"erro": "Papel inválido. Use dono, membro ou leitor."}), 400
    membro = banco.buscar_membro(sessao["empresa_id"], usuario_id)
    if membro is None:
        return jsonify({"erro": "Pessoa não encontrada na empresa."}), 404
    # A empresa nunca fica sem dono.
    if (membro["papel"] == "dono" and papel != "dono"
            and banco.contar_donos(sessao["empresa_id"]) <= 1):
        return jsonify({"erro": "A empresa precisa de pelo menos um dono. "
                                "Promova outra pessoa antes."}), 409
    banco.alterar_papel(sessao["empresa_id"], usuario_id, papel)
    _auditar(sessao, "papel_alterado",
             f"{membro['nome']} ({membro['email']}): "
             f"{membro['papel']} → {papel}")
    return jsonify({"ok": True})


@app.delete("/api/equipe/<int:usuario_id>")
def remover_membro(usuario_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    if usuario_id == sessao["usuario_id"]:
        return jsonify({"erro": "Você não pode remover a si mesmo."}), 409
    membro = banco.buscar_membro(sessao["empresa_id"], usuario_id)
    if membro is None:
        return jsonify({"erro": "Pessoa não encontrada na empresa."}), 404
    if (membro["papel"] == "dono"
            and banco.contar_donos(sessao["empresa_id"]) <= 1):
        return jsonify({"erro": "A empresa precisa de pelo menos um dono."}), 409
    banco.remover_membro(sessao["empresa_id"], usuario_id)
    _auditar(sessao, "membro_removido",
             f"{membro['nome']} ({membro['email']})")
    return jsonify({"ok": True})


# ---------- Recuperação de senha ----------

@app.post("/api/recuperar-senha")
def recuperar_senha():
    """Resposta sempre igual, exista o e-mail ou não."""
    dados = request.get_json(silent=True) or {}
    email = _texto(dados, "email", 5, 254)
    if email and EMAIL_VALIDO.match(email):
        usuario = banco.buscar_usuario_por_email(email.lower())
        if usuario and banco.contar_recuperacoes_recentes(
                usuario["id"]) < banco.MAX_RECUPERACOES_POR_HORA:
            token = banco.criar_recuperacao(usuario["id"])
            email_envio.enviar_recuperacao_senha(usuario["email"], token)
    return jsonify({"ok": True, "mensagem":
                    "Se esse e-mail tiver conta, enviamos um link para "
                    "redefinir a senha. Confira a caixa de entrada e o spam."})


@app.post("/api/redefinir-senha")
def redefinir_senha():
    dados = request.get_json(silent=True) or {}
    token = dados.get("token")
    senha = dados.get("senha")
    if not isinstance(token, str) or not token:
        return jsonify({"erro": "Link inválido. Peça um novo link de "
                                "recuperação."}), 400
    erro_senha = _erro_senha_fraca(senha)
    if erro_senha:
        return erro_senha
    concluida = banco.concluir_recuperacao(
        token, generate_password_hash(senha, method="scrypt"))
    if not concluida:
        return jsonify({"erro": "Link inválido, expirado ou já usado. "
                                "Peça um novo link de recuperação."}), 400
    try:
        banco.registrar_auditoria(concluida["empresa_id"],
                                  concluida["usuario_id"],
                                  concluida["nome"], "senha_redefinida")
    except Exception:
        logger.exception("Falha ao registrar auditoria (senha)")
    return jsonify({"ok": True, "mensagem":
                    "Senha redefinida. Entre com a senha nova."})


# ---------- Exportações: Excel e apresentação ----------

def _exportar(gerador, tipo, nome_arquivo, rotulo):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    resultado = request.get_json(silent=True)
    if not isinstance(resultado, dict) or not resultado.get("kpis"):
        return jsonify({"erro": "Gere o dashboard antes de baixar o relatório."}), 400
    erro_plano = exigir_modelo(sessao, resultado.get("modelo"))
    if erro_plano:
        return erro_plano
    try:
        conteudo = gerador(resultado)
    except Exception:
        logger.exception("Falha inesperada ao gerar %s", rotulo)
        return jsonify({"erro": f"Algo deu errado ao gerar {rotulo}. "
                                "Tente novamente."}), 500
    return Response(conteudo, mimetype=tipo, headers={
        "Content-Disposition": f"attachment; filename={nome_arquivo}",
    })


@app.post("/api/relatorio-excel")
def relatorio_excel():
    return _exportar(
        gerar_excel,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "relatorio-aurimetrics.xlsx", "a planilha")


@app.post("/api/relatorio-apresentacao")
def relatorio_apresentacao():
    return _exportar(
        gerar_apresentacao,
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "relatorio-aurimetrics.pptx", "a apresentação")


# ---------- Agendamento de relatório por e-mail ----------

HORA_VALIDA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


@app.get("/api/agendamento")
def agendamento():
    sessao, erro = exigir_login()
    if erro:
        return erro
    dados = banco.obter_agendamento(sessao["empresa_id"])
    dados["ativo"] = bool(dados["ativo"])
    dados.pop("empresa_id", None)
    return jsonify({"agendamento": dados})


@app.put("/api/agendamento")
def salvar_agendamento():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    ativo = dados.get("ativo")
    dia_semana = dados.get("dia_semana")
    hora = dados.get("hora")
    email_destino = _texto(dados, "email_destino", 0, 254) or ""
    if not isinstance(ativo, bool):
        return jsonify({"erro": "Informe se o agendamento está ativo."}), 400
    if (not isinstance(dia_semana, int) or isinstance(dia_semana, bool)
            or not 0 <= dia_semana <= 6):
        return jsonify({"erro": "Dia da semana inválido."}), 400
    if not isinstance(hora, str) or not HORA_VALIDA.match(hora):
        return jsonify({"erro": "Horário inválido. Use o formato HH:MM."}), 400
    if ativo and not EMAIL_VALIDO.match(email_destino):
        return jsonify({"erro": "Informe um e-mail válido para receber "
                                "o relatório."}), 400
    salvo = banco.salvar_agendamento(
        sessao["empresa_id"], ativo, dia_semana, hora,
        email_destino.lower())
    salvo["ativo"] = bool(salvo["ativo"])
    salvo.pop("empresa_id", None)
    _auditar(sessao, "agendamento_alterado",
             f"{'ativo' if ativo else 'inativo'} · dia {dia_semana} "
             f"às {hora} · {email_destino}")
    return jsonify({"agendamento": salvo})


# ---------- Meta x realizado ----------

def _metas_com_realizado(empresa_id, plano=None):
    """Metas da empresa com o realizado do relatório mais recente.

    Com plano informado, metas de modelos fora dele ficam escondidas
    (guardadas, sem apagar) até um plano que inclua o modelo.
    """
    liberados = planos.modelos_do_plano(plano)
    ultimos = {r["modelo"]: r
               for r in banco.ultimos_relatorios_por_modelo(empresa_id)}
    metas = []
    for meta in banco.listar_metas(empresa_id):
        if meta["modelo"] not in liberados:
            continue
        registro = ultimos.get(meta["modelo"])
        realizado = None
        formato = "numero"
        if registro:
            for kpi in registro["resultado"].get("kpis", []):
                if isinstance(kpi, dict) and kpi.get("rotulo") == meta["indicador"]:
                    realizado = kpi.get("valor")
                    formato = kpi.get("formato", "numero")
                    break
        percentual = None
        if isinstance(realizado, (int, float)) and meta["valor_meta"]:
            percentual = round(realizado / meta["valor_meta"] * 100, 1)
        metas.append({**meta, "realizado": realizado, "formato": formato,
                      "percentual": percentual,
                      "modelo_nome": (registro or {}).get("modelo_nome",
                                                          meta["modelo"])})
    return metas


@app.get("/api/metas")
def metas():
    sessao, erro = exigir_login()
    if erro:
        return erro
    return jsonify({"metas": _metas_com_realizado(sessao["empresa_id"],
                             sessao.get("empresa_plano"))})


@app.put("/api/metas")
def definir_meta():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    modelo = _texto(dados, "modelo", 2, 40)
    indicador = _texto(dados, "indicador", 2, 120)
    valor_meta = dados.get("valor_meta")
    modelos_validos = {m["id"] for m in listar_modelos()}
    if modelo not in modelos_validos:
        return jsonify({"erro": "Modelo inválido."}), 400
    erro_plano = exigir_modelo(sessao, modelo)
    if erro_plano:
        return erro_plano
    if not indicador:
        return jsonify({"erro": "Informe o indicador da meta "
                                "(ex.: Receita total)."}), 400
    if (not isinstance(valor_meta, (int, float))
            or isinstance(valor_meta, bool) or valor_meta <= 0):
        return jsonify({"erro": "A meta precisa ser um valor maior "
                                "que zero."}), 400
    banco.definir_meta(sessao["empresa_id"], modelo, indicador,
                       float(valor_meta))
    _auditar(sessao, "meta_definida",
             f"{modelo} · {indicador}: {valor_meta}")
    return jsonify({"metas": _metas_com_realizado(sessao["empresa_id"],
                             sessao.get("empresa_plano"))})


@app.delete("/api/metas/<int:meta_id>")
def excluir_meta(meta_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    if not banco.excluir_meta(sessao["empresa_id"], meta_id):
        return jsonify({"erro": "Meta não encontrada."}), 404
    _auditar(sessao, "meta_excluida", f"meta {meta_id}")
    return jsonify({"ok": True})


# ---------- Importar do Google Sheets ----------

@app.get("/api/google/status")
def google_status():
    sessao, erro = exigir_login()
    if erro:
        return erro
    return jsonify(google_sheets.status_conexao_privada())


@app.post("/api/importar-google-sheets")
def importar_google_sheets():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono", "membro")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    planilha_id = google_sheets.extrair_id_planilha(dados.get("link"))
    modelo = dados.get("modelo", "vendas")
    erro_plano = exigir_modelo(sessao, modelo)
    if erro_plano:
        return erro_plano
    unidade = _texto(dados, "unidade", 0, 80) or ""
    if not planilha_id:
        return jsonify({"erro": "Cole o link da planilha do Google Sheets "
                                "(docs.google.com/spreadsheets/...), com o "
                                "compartilhamento como \"qualquer pessoa com "
                                "o link pode ver\"."}), 400
    try:
        conteudo = google_sheets.baixar_csv_publico(planilha_id)
    except google_sheets.ErroGoogleSheets as erro_google:
        return jsonify({"erro": str(erro_google)}), 422
    try:
        resultado = processar(conteudo, "google-sheets.csv", modelo)
    except ErroPlanilha as erro_planilha:
        return jsonify({"erro": str(erro_planilha)}), 422
    except Exception:
        logger.exception("Falha inesperada ao importar do Google Sheets")
        return jsonify({"erro": "Algo deu errado ao importar a planilha. "
                                "Tente novamente."}), 500
    try:
        resultado["relatorio_id"] = banco.salvar_relatorio(
            sessao["empresa_id"], sessao["usuario_id"], "google-sheets.csv",
            resultado, unidade=unidade)
        resultado["unidade"] = unidade
    except Exception:
        logger.exception("Falha ao salvar relatório importado")
        resultado["relatorio_id"] = None
        resultado["aviso_historico"] = (
            "O dashboard foi gerado, mas não consegui salvar no histórico.")
    _auditar(sessao, "importacao_google_sheets",
             f"{resultado['modelo_nome']}"
             + (f" · unidade {unidade}" if unidade else ""))
    return jsonify(resultado)


# ---------- Comparar filiais/unidades ----------

@app.get("/api/comparar-unidades")
def comparar_unidades():
    sessao, erro = exigir_login()
    if erro:
        return erro
    modelo = request.args.get("modelo", "vendas")
    erro_plano = exigir_modelo(sessao, modelo)
    if erro_plano:
        return erro_plano
    registros = banco.ultimos_relatorios_por_unidade(
        sessao["empresa_id"], modelo)
    indicadores = []
    unidades = []
    for registro in registros:
        kpis = {}
        for kpi in registro["resultado"].get("kpis", []):
            if isinstance(kpi, dict) and kpi.get("rotulo"):
                kpis[kpi["rotulo"]] = {"valor": kpi.get("valor"),
                                       "formato": kpi.get("formato",
                                                          "numero")}
                if kpi["rotulo"] not in indicadores:
                    indicadores.append(kpi["rotulo"])
        unidades.append({"unidade": registro["unidade"],
                         "criado_em": registro["criado_em"], "kpis": kpis})
    return jsonify({"modelo": modelo, "indicadores": indicadores,
                    "unidades": unidades,
                    "todas_unidades": banco.unidades_da_empresa(
                        sessao["empresa_id"])})


# ---------- Auditoria (só o dono consulta) ----------

@app.get("/api/auditoria")
def auditoria():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    return jsonify({"registros": banco.listar_auditoria(
        sessao["empresa_id"])})


# ---------- Planilhas-modelo prontas ----------

@app.get("/api/modelos/<modelo_id>/planilha-modelo")
def planilha_modelo(modelo_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_plano = exigir_modelo(sessao, modelo_id)
    if erro_plano:
        return erro_plano
    conteudo = gerar_planilha_modelo(modelo_id)
    if conteudo is None:
        return jsonify({"erro": "Modelo não encontrado."}), 404
    return Response(
        conteudo,
        mimetype=("application/vnd.openxmlformats-officedocument"
                  ".spreadsheetml.sheet"),
        headers={"Content-Disposition":
                 f"attachment; filename={nome_arquivo_modelo(modelo_id)}"})


# ---------- Contabilidade terceirizada ----------
# Escritório que atende várias empresas: carteira de clientes,
# documentos, obrigações, fechamento mensal, honorários e tarefas.
# Leitor consulta; dono e membro registram; excluir pede dono.

def _competencia_do_pedido(dados=None):
    from datetime import date as _date
    valor = (dados or {}).get("competencia") or request.args.get("competencia")
    if not valor:
        hoje = _date.today()
        return f"{hoje.year:04d}-{hoje.month:02d}", None
    if not contabilidade.competencia_valida(valor):
        return None, (jsonify({"erro": "Competência inválida. "
                                       "Use o formato AAAA-MM."}), 400)
    return valor, None


def _cliente_do_escritorio(sessao, cliente_id):
    if not isinstance(cliente_id, int) or isinstance(cliente_id, bool):
        return None
    return banco.buscar_cliente_contabil(sessao["empresa_id"], cliente_id)


def _responsavel_valido(sessao, responsavel_id):
    if responsavel_id is None:
        return None, None
    if (not isinstance(responsavel_id, int)
            or isinstance(responsavel_id, bool)
            or banco.buscar_membro(sessao["empresa_id"],
                                   responsavel_id) is None):
        return None, (jsonify({"erro": "Responsável não encontrado "
                                       "na equipe."}), 400)
    return responsavel_id, None


def _numero_positivo(dados, campo, permitir_zero=False):
    valor = dados.get(campo)
    if (not isinstance(valor, (int, float)) or isinstance(valor, bool)
            or valor < 0 or (valor == 0 and not permitir_zero)):
        return None
    return float(valor)


@app.get("/api/contabilidade/clientes")
def contabilidade_clientes():
    sessao, erro = exigir_login()
    if erro:
        return erro
    return jsonify({"clientes": banco.listar_clientes_contabeis(
        sessao["empresa_id"], somente_ativos=False)})


def _validar_cliente(dados, parcial=False):
    resultado = {}
    nome = _texto(dados, "nome", 2, 160)
    if nome:
        resultado["nome"] = nome
    elif not parcial:
        return None, "Informe o nome da empresa cliente."
    for campo, limite in (("documento", 30), ("regime", 60),
                          ("documentos_esperados", 500)):
        if campo in dados:
            valor = _texto(dados, campo, 0, limite)
            if valor is None:
                return None, f"Campo {campo} inválido."
            resultado[campo] = valor
    if "contato_email" in dados:
        email = _texto(dados, "contato_email", 0, 254) or ""
        if email and not EMAIL_VALIDO.match(email):
            return None, "E-mail de contato inválido."
        resultado["contato_email"] = email.lower()
    if "honorario_mensal" in dados:
        valor = _numero_positivo(dados, "honorario_mensal",
                                 permitir_zero=True)
        if valor is None:
            return None, "Honorário mensal inválido."
        resultado["honorario_mensal"] = round(valor, 2)
    if "dia_vencimento_honorario" in dados:
        dia = dados.get("dia_vencimento_honorario")
        if (not isinstance(dia, int) or isinstance(dia, bool)
                or not 1 <= dia <= 31):
            return None, "Dia de vencimento do honorário inválido (1 a 31)."
        resultado["dia_vencimento_honorario"] = dia
    if "ativo" in dados:
        if not isinstance(dados["ativo"], bool):
            return None, "Campo ativo inválido."
        resultado["ativo"] = 1 if dados["ativo"] else 0
    return resultado, None


@app.post("/api/contabilidade/clientes")
def contabilidade_criar_cliente():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono", "membro")
    if erro_papel:
        return erro_papel
    dados, problema = _validar_cliente(request.get_json(silent=True) or {})
    if problema:
        return jsonify({"erro": problema}), 400
    cliente_id = banco.criar_cliente_contabil(sessao["empresa_id"], dados)
    _auditar(sessao, "cliente_contabil_criado", dados["nome"])
    return jsonify({"cliente": banco.buscar_cliente_contabil(
        sessao["empresa_id"], cliente_id)}), 201


@app.patch("/api/contabilidade/clientes/<int:cliente_id>")
def contabilidade_atualizar_cliente(cliente_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono", "membro")
    if erro_papel:
        return erro_papel
    if _cliente_do_escritorio(sessao, cliente_id) is None:
        return jsonify({"erro": "Cliente não encontrado."}), 404
    dados, problema = _validar_cliente(
        request.get_json(silent=True) or {}, parcial=True)
    if problema or not dados:
        return jsonify({"erro": problema or "Nada para atualizar."}), 400
    banco.atualizar_cliente_contabil(sessao["empresa_id"], cliente_id, dados)
    _auditar(sessao, "cliente_contabil_atualizado", f"cliente {cliente_id}")
    return jsonify({"cliente": banco.buscar_cliente_contabil(
        sessao["empresa_id"], cliente_id)})


@app.delete("/api/contabilidade/clientes/<int:cliente_id>")
def contabilidade_excluir_cliente(cliente_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    cliente = _cliente_do_escritorio(sessao, cliente_id)
    if cliente is None or not banco.excluir_cliente_contabil(
            sessao["empresa_id"], cliente_id):
        return jsonify({"erro": "Cliente não encontrado."}), 404
    _auditar(sessao, "cliente_contabil_excluido", cliente["nome"])
    return jsonify({"ok": True})


@app.get("/api/contabilidade/carteira")
def contabilidade_carteira():
    sessao, erro = exigir_login()
    if erro:
        return erro
    competencia, problema = _competencia_do_pedido()
    if problema:
        return problema
    empresa_id = sessao["empresa_id"]
    carteira = contabilidade.montar_carteira(
        banco.listar_clientes_contabeis(empresa_id),
        banco.listar_documentos_clientes(empresa_id, competencia),
        banco.listar_obrigacoes(empresa_id, competencia),
        banco.listar_honorarios(empresa_id, competencia),
        banco.listar_tarefas_contabeis(empresa_id),
    )
    return jsonify({"competencia": competencia, "carteira": carteira,
                    "resumo": {
                        "clientes": len(carteira),
                        "em_dia": sum(1 for c in carteira if c["em_dia"]),
                        "com_pendencia": sum(
                            1 for c in carteira if not c["em_dia"]),
                    }})


@app.post("/api/contabilidade/documentos")
def contabilidade_registrar_documento():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono", "membro")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    cliente = _cliente_do_escritorio(sessao, dados.get("cliente_id"))
    if cliente is None:
        return jsonify({"erro": "Cliente não encontrado."}), 404
    competencia, problema = _competencia_do_pedido(dados)
    if problema:
        return problema
    tipo_documento = _texto(dados, "tipo_documento", 2, 120)
    if not tipo_documento:
        return jsonify({"erro": "Informe o tipo de documento recebido."}), 400
    recebido_em = dados.get("recebido_em")
    if recebido_em is not None and not contabilidade.data_valida(recebido_em):
        return jsonify({"erro": "Data de recebimento inválida."}), 400
    from datetime import date as _date
    documento_id = banco.registrar_documento_cliente(
        sessao["empresa_id"], cliente["id"], competencia, tipo_documento,
        _texto(dados, "observacao", 0, 300) or "",
        recebido_em or _date.today().isoformat(), sessao["usuario_id"])
    _auditar(sessao, "documento_cliente_recebido",
             f"{cliente['nome']} · {tipo_documento} · {competencia}")
    return jsonify({"ok": True, "documento_id": documento_id}), 201


@app.delete("/api/contabilidade/documentos/<int:documento_id>")
def contabilidade_excluir_documento(documento_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    if not banco.excluir_documento_cliente(sessao["empresa_id"],
                                           documento_id):
        return jsonify({"erro": "Documento não encontrado."}), 404
    _auditar(sessao, "documento_cliente_excluido",
             f"documento {documento_id}")
    return jsonify({"ok": True})


@app.get("/api/contabilidade/obrigacoes")
def contabilidade_obrigacoes():
    sessao, erro = exigir_login()
    if erro:
        return erro
    competencia = request.args.get("competencia")
    if competencia and not contabilidade.competencia_valida(competencia):
        return jsonify({"erro": "Competência inválida. Use AAAA-MM."}), 400
    cliente_id = request.args.get("cliente_id", type=int)
    obrigacoes = contabilidade.enriquecer_obrigacoes(
        banco.listar_obrigacoes(sessao["empresa_id"], competencia,
                                cliente_id))
    return jsonify({"obrigacoes": obrigacoes, "resumo": {
        "pendentes": sum(1 for o in obrigacoes
                         if o["status"] != "concluida"),
        "atrasadas": sum(1 for o in obrigacoes
                         if o["situacao"] == "atrasada"),
        "vencem_hoje": sum(1 for o in obrigacoes
                           if o["situacao"] == "vence_hoje"),
    }})


@app.post("/api/contabilidade/obrigacoes")
def contabilidade_criar_obrigacao():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono", "membro")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    cliente = _cliente_do_escritorio(sessao, dados.get("cliente_id"))
    if cliente is None:
        return jsonify({"erro": "Cliente não encontrado."}), 404
    titulo = _texto(dados, "titulo", 2, 160)
    tipo = dados.get("tipo", "outra")
    competencia, problema = _competencia_do_pedido(dados)
    if problema:
        return problema
    if not titulo:
        return jsonify({"erro": "Informe o título da obrigação."}), 400
    if tipo not in banco.TIPOS_OBRIGACAO:
        return jsonify({"erro": "Tipo de obrigação inválido."}), 400
    if not contabilidade.data_valida(dados.get("vencimento")):
        return jsonify({"erro": "Vencimento inválido. Use AAAA-MM-DD."}), 400
    responsavel_id, problema = _responsavel_valido(
        sessao, dados.get("responsavel_id"))
    if problema:
        return problema
    obrigacao_id = banco.criar_obrigacao(
        sessao["empresa_id"], cliente["id"], titulo, tipo, competencia,
        dados["vencimento"], responsavel_id)
    _auditar(sessao, "obrigacao_criada",
             f"{cliente['nome']} · {titulo} · vence {dados['vencimento']}")
    return jsonify({"ok": True, "obrigacao_id": obrigacao_id}), 201


@app.patch("/api/contabilidade/obrigacoes/<int:obrigacao_id>")
def contabilidade_atualizar_obrigacao(obrigacao_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono", "membro")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    atualizacao = {}
    if "status" in dados:
        if dados["status"] not in ("pendente", "concluida"):
            return jsonify({"erro": "Status inválido."}), 400
        atualizacao["status"] = dados["status"]
    if "titulo" in dados:
        titulo = _texto(dados, "titulo", 2, 160)
        if not titulo:
            return jsonify({"erro": "Título inválido."}), 400
        atualizacao["titulo"] = titulo
    if "tipo" in dados:
        if dados["tipo"] not in banco.TIPOS_OBRIGACAO:
            return jsonify({"erro": "Tipo de obrigação inválido."}), 400
        atualizacao["tipo"] = dados["tipo"]
    if "vencimento" in dados:
        if not contabilidade.data_valida(dados["vencimento"]):
            return jsonify({"erro": "Vencimento inválido."}), 400
        atualizacao["vencimento"] = dados["vencimento"]
    if "competencia" in dados:
        if not contabilidade.competencia_valida(dados["competencia"]):
            return jsonify({"erro": "Competência inválida."}), 400
        atualizacao["competencia"] = dados["competencia"]
    if "responsavel_id" in dados:
        responsavel_id, problema = _responsavel_valido(
            sessao, dados.get("responsavel_id"))
        if problema:
            return problema
        atualizacao["responsavel_id"] = responsavel_id
    if not atualizacao:
        return jsonify({"erro": "Nada para atualizar."}), 400
    if not banco.atualizar_obrigacao(sessao["empresa_id"], obrigacao_id,
                                     atualizacao):
        return jsonify({"erro": "Obrigação não encontrada."}), 404
    _auditar(sessao, "obrigacao_atualizada", f"obrigação {obrigacao_id}")
    return jsonify({"ok": True})


@app.delete("/api/contabilidade/obrigacoes/<int:obrigacao_id>")
def contabilidade_excluir_obrigacao(obrigacao_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    if not banco.excluir_obrigacao(sessao["empresa_id"], obrigacao_id):
        return jsonify({"erro": "Obrigação não encontrada."}), 404
    _auditar(sessao, "obrigacao_excluida", f"obrigação {obrigacao_id}")
    return jsonify({"ok": True})


def _fechamento_do_cliente(sessao, cliente, competencia):
    empresa_id = sessao["empresa_id"]
    honorarios = banco.listar_honorarios(empresa_id, competencia,
                                         cliente["id"])
    return contabilidade.montar_fechamento(
        cliente, competencia,
        banco.listar_documentos_clientes(empresa_id, competencia,
                                         cliente["id"]),
        banco.listar_obrigacoes(empresa_id, competencia, cliente["id"]),
        honorarios[0] if honorarios else None,
        banco.listar_tarefas_contabeis(empresa_id, cliente["id"]),
        banco.itens_fechamento_manuais(empresa_id, cliente["id"],
                                       competencia))


@app.get("/api/contabilidade/fechamento")
def contabilidade_fechamento():
    sessao, erro = exigir_login()
    if erro:
        return erro
    cliente = _cliente_do_escritorio(
        sessao, request.args.get("cliente_id", type=int))
    if cliente is None:
        return jsonify({"erro": "Cliente não encontrado."}), 404
    competencia, problema = _competencia_do_pedido()
    if problema:
        return problema
    return jsonify({"fechamento": _fechamento_do_cliente(
        sessao, cliente, competencia)})


@app.put("/api/contabilidade/fechamento")
def contabilidade_definir_fechamento():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono", "membro")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    cliente = _cliente_do_escritorio(sessao, dados.get("cliente_id"))
    if cliente is None:
        return jsonify({"erro": "Cliente não encontrado."}), 404
    competencia, problema = _competencia_do_pedido(dados)
    if problema:
        return problema
    item = dados.get("item")
    if item not in banco.ITENS_FECHAMENTO_MANUAIS:
        return jsonify({"erro": "Item de fechamento inválido. Itens "
                                "automáticos vêm dos registros reais."}), 400
    if not isinstance(dados.get("concluido"), bool):
        return jsonify({"erro": "Informe se o item está concluído."}), 400
    banco.definir_item_fechamento(
        sessao["empresa_id"], cliente["id"], competencia, item,
        dados["concluido"], sessao["usuario_id"])
    _auditar(sessao, "fechamento_item_alterado",
             f"{cliente['nome']} · {competencia} · {item}: "
             f"{'concluído' if dados['concluido'] else 'pendente'}")
    return jsonify({"fechamento": _fechamento_do_cliente(
        sessao, cliente, competencia)})


@app.get("/api/contabilidade/honorarios")
def contabilidade_honorarios():
    sessao, erro = exigir_login()
    if erro:
        return erro
    competencia = request.args.get("competencia")
    if competencia and not contabilidade.competencia_valida(competencia):
        return jsonify({"erro": "Competência inválida. Use AAAA-MM."}), 400
    honorarios = contabilidade.enriquecer_honorarios(
        banco.listar_honorarios(
            sessao["empresa_id"], competencia,
            request.args.get("cliente_id", type=int)))
    return jsonify({"honorarios": honorarios,
                    "resumo": contabilidade.resumo_honorarios(honorarios)})


@app.post("/api/contabilidade/honorarios/gerar")
def contabilidade_gerar_honorarios():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono", "membro")
    if erro_papel:
        return erro_papel
    competencia, problema = _competencia_do_pedido(
        request.get_json(silent=True) or {})
    if problema:
        return problema
    criados = banco.gerar_honorarios_competencia(
        sessao["empresa_id"], competencia,
        contabilidade.vencimento_honorario)
    _auditar(sessao, "honorarios_gerados",
             f"{competencia} · {criados} cobrança(s)")
    honorarios = contabilidade.enriquecer_honorarios(
        banco.listar_honorarios(sessao["empresa_id"], competencia))
    return jsonify({"criados": criados, "honorarios": honorarios,
                    "resumo": contabilidade.resumo_honorarios(honorarios)})


@app.post("/api/contabilidade/honorarios")
def contabilidade_criar_honorario():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono", "membro")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    cliente = _cliente_do_escritorio(sessao, dados.get("cliente_id"))
    if cliente is None:
        return jsonify({"erro": "Cliente não encontrado."}), 404
    competencia, problema = _competencia_do_pedido(dados)
    if problema:
        return problema
    valor = _numero_positivo(dados, "valor")
    if valor is None:
        return jsonify({"erro": "Valor do honorário inválido."}), 400
    vencimento = dados.get("vencimento") or contabilidade.vencimento_honorario(
        competencia, cliente["dia_vencimento_honorario"])
    if not contabilidade.data_valida(vencimento):
        return jsonify({"erro": "Vencimento inválido."}), 400
    if not banco.criar_honorario(sessao["empresa_id"], cliente["id"],
                                 competencia, round(valor, 2), vencimento):
        return jsonify({"erro": "Honorário já pago nesta competência; "
                                "não alterei o valor."}), 409
    _auditar(sessao, "honorario_registrado",
             f"{cliente['nome']} · {competencia}")
    return jsonify({"ok": True}), 201


@app.patch("/api/contabilidade/honorarios/<int:honorario_id>")
def contabilidade_atualizar_honorario(honorario_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono", "membro")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    atualizacao = {}
    if "pago" in dados:
        if not isinstance(dados["pago"], bool):
            return jsonify({"erro": "Informe se o honorário foi pago."}), 400
        atualizacao["pago"] = dados["pago"]
        if dados.get("pago_em") is not None:
            if not contabilidade.data_valida(dados["pago_em"]):
                return jsonify({"erro": "Data de pagamento inválida."}), 400
            atualizacao["pago_em"] = dados["pago_em"]
    if "valor" in dados:
        valor = _numero_positivo(dados, "valor")
        if valor is None:
            return jsonify({"erro": "Valor inválido."}), 400
        atualizacao["valor"] = round(valor, 2)
    if "vencimento" in dados:
        if not contabilidade.data_valida(dados["vencimento"]):
            return jsonify({"erro": "Vencimento inválido."}), 400
        atualizacao["vencimento"] = dados["vencimento"]
    if "forma_pagamento" in dados:
        forma = _texto(dados, "forma_pagamento", 0, 60)
        if forma is None:
            return jsonify({"erro": "Forma de pagamento inválida."}), 400
        atualizacao["forma_pagamento"] = forma
    if not atualizacao:
        return jsonify({"erro": "Nada para atualizar."}), 400
    if not banco.atualizar_honorario(sessao["empresa_id"], honorario_id,
                                     atualizacao):
        return jsonify({"erro": "Honorário não encontrado."}), 404
    _auditar(sessao, "honorario_atualizado", f"honorário {honorario_id}")
    return jsonify({"ok": True})


@app.delete("/api/contabilidade/honorarios/<int:honorario_id>")
def contabilidade_excluir_honorario(honorario_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    if not banco.excluir_honorario(sessao["empresa_id"], honorario_id):
        return jsonify({"erro": "Honorário não encontrado."}), 404
    _auditar(sessao, "honorario_excluido", f"honorário {honorario_id}")
    return jsonify({"ok": True})


@app.get("/api/contabilidade/tarefas")
def contabilidade_tarefas():
    sessao, erro = exigir_login()
    if erro:
        return erro
    tarefas = contabilidade.enriquecer_tarefas(
        banco.listar_tarefas_contabeis(
            sessao["empresa_id"],
            request.args.get("cliente_id", type=int),
            somente_abertas=request.args.get("abertas") == "1"))
    return jsonify({"tarefas": tarefas, "resumo": {
        "abertas": sum(1 for t in tarefas if t["status"] == "aberta"),
        "atrasadas": sum(1 for t in tarefas
                         if t["situacao"] == "atrasada"),
    }})


@app.post("/api/contabilidade/tarefas")
def contabilidade_criar_tarefa():
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono", "membro")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    cliente = _cliente_do_escritorio(sessao, dados.get("cliente_id"))
    if cliente is None:
        return jsonify({"erro": "Cliente não encontrado."}), 404
    titulo = _texto(dados, "titulo", 2, 200)
    if not titulo:
        return jsonify({"erro": "Informe o título da tarefa."}), 400
    if not contabilidade.data_valida(dados.get("prazo")):
        return jsonify({"erro": "Prazo inválido. Use AAAA-MM-DD."}), 400
    prioridade = dados.get("prioridade", "normal")
    if prioridade not in banco.PRIORIDADES_TAREFA:
        return jsonify({"erro": "Prioridade inválida."}), 400
    responsavel_id, problema = _responsavel_valido(
        sessao, dados.get("responsavel_id"))
    if problema:
        return problema
    tarefa_id = banco.criar_tarefa_contabil(
        sessao["empresa_id"], cliente["id"], titulo, dados["prazo"],
        responsavel_id, prioridade, sessao["usuario_id"])
    _auditar(sessao, "tarefa_contabil_criada",
             f"{cliente['nome']} · {titulo}")
    return jsonify({"ok": True, "tarefa_id": tarefa_id}), 201


@app.patch("/api/contabilidade/tarefas/<int:tarefa_id>")
def contabilidade_atualizar_tarefa(tarefa_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono", "membro")
    if erro_papel:
        return erro_papel
    dados = request.get_json(silent=True) or {}
    atualizacao = {}
    if "status" in dados:
        if dados["status"] not in ("aberta", "concluida"):
            return jsonify({"erro": "Status inválido."}), 400
        atualizacao["status"] = dados["status"]
    if "titulo" in dados:
        titulo = _texto(dados, "titulo", 2, 200)
        if not titulo:
            return jsonify({"erro": "Título inválido."}), 400
        atualizacao["titulo"] = titulo
    if "prazo" in dados:
        if not contabilidade.data_valida(dados["prazo"]):
            return jsonify({"erro": "Prazo inválido."}), 400
        atualizacao["prazo"] = dados["prazo"]
    if "prioridade" in dados:
        if dados["prioridade"] not in banco.PRIORIDADES_TAREFA:
            return jsonify({"erro": "Prioridade inválida."}), 400
        atualizacao["prioridade"] = dados["prioridade"]
    if "responsavel_id" in dados:
        responsavel_id, problema = _responsavel_valido(
            sessao, dados.get("responsavel_id"))
        if problema:
            return problema
        atualizacao["responsavel_id"] = responsavel_id
    if not atualizacao:
        return jsonify({"erro": "Nada para atualizar."}), 400
    if not banco.atualizar_tarefa_contabil(sessao["empresa_id"], tarefa_id,
                                           atualizacao):
        return jsonify({"erro": "Tarefa não encontrada."}), 404
    _auditar(sessao, "tarefa_contabil_atualizada", f"tarefa {tarefa_id}")
    return jsonify({"ok": True})


@app.delete("/api/contabilidade/tarefas/<int:tarefa_id>")
def contabilidade_excluir_tarefa(tarefa_id):
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    erro_papel = exigir_papel(sessao, "dono")
    if erro_papel:
        return erro_papel
    if not banco.excluir_tarefa_contabil(sessao["empresa_id"], tarefa_id):
        return jsonify({"erro": "Tarefa não encontrada."}), 404
    _auditar(sessao, "tarefa_contabil_excluida", f"tarefa {tarefa_id}")
    return jsonify({"ok": True})


@app.post("/api/contabilidade/relatorio-cliente")
def contabilidade_relatorio_cliente():
    """PDF mensal com a identidade do escritório para enviar ao cliente."""
    sessao, erro = exigir_login()
    if erro:
        return erro
    erro_csrf = exigir_csrf(sessao)
    if erro_csrf:
        return erro_csrf
    dados = request.get_json(silent=True) or {}
    cliente = _cliente_do_escritorio(sessao, dados.get("cliente_id"))
    if cliente is None:
        return jsonify({"erro": "Cliente não encontrado."}), 404
    competencia, problema = _competencia_do_pedido(dados)
    if problema:
        return problema
    empresa_id = sessao["empresa_id"]
    honorarios = contabilidade.enriquecer_honorarios(
        banco.listar_honorarios(empresa_id, competencia, cliente["id"]))
    resultado = dados.get("resultado")
    if resultado is not None and not isinstance(resultado, dict):
        return jsonify({"erro": "Resultado do dashboard inválido."}), 400
    try:
        pdf = gerar_pdf_cliente(
            sessao["empresa_nome"], cliente, competencia,
            _fechamento_do_cliente(sessao, cliente, competencia),
            contabilidade.enriquecer_obrigacoes(
                banco.listar_obrigacoes(empresa_id, competencia,
                                        cliente["id"])),
            honorarios[0] if honorarios else None,
            resultado)
    except Exception:
        logger.exception("Falha inesperada ao gerar relatório do cliente")
        return jsonify({"erro": "Algo deu errado ao gerar o PDF. "
                                "Tente novamente."}), 500
    _auditar(sessao, "relatorio_cliente_gerado",
             f"{cliente['nome']} · {competencia}")
    return Response(pdf, mimetype="application/pdf", headers={
        "Content-Disposition":
            f"attachment; filename=relatorio-{competencia}.pdf",
    })


@app.errorhandler(413)
def arquivo_grande(_erro):
    return jsonify({"erro": "Arquivo maior que 50 MB. Reduza a planilha e tente de novo."}), 413


@app.errorhandler(404)
def nao_encontrado(_erro):
    return jsonify({"erro": "Endereço não encontrado."}), 404


@app.errorhandler(500)
def erro_interno(_erro):
    # Nunca devolver a página de erro padrão com detalhe interno.
    logger.exception("Erro interno não tratado")
    return jsonify({"erro": "Algo deu errado no servidor. "
                            "Tente novamente."}), 500


if __name__ == "__main__":
    porta = int(os.environ.get("PORTA", "5000"))
    app.run(host="0.0.0.0", port=porta, debug=False)
