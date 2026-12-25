"""Envio de e-mail do Aurimetrics (convites, recuperação e agendamento).

O envio é desacoplado do resto do sistema: quem chama só usa
enviar_email() e as funções de mensagem abaixo. Sem SMTP configurado
o sistema continua funcionando — a mensagem simplesmente não sai e o
log registra apenas que o envio está desligado (nunca o conteúdo,
nunca o link, nunca o token).

Para ligar o envio de verdade, defina no ambiente (ver .env.example):

    SMTP_HOST, SMTP_PORTA (587), SMTP_USUARIO, SMTP_SENHA,
    SMTP_REMETENTE, SMTP_TLS=1 e AURIMETRICS_URL_BASE
    (endereço público do portal, usado nos links de convite e de
    recuperação de senha).

Qualquer provedor com SMTP serve (o e-mail da própria empresa, um
serviço transacional etc.); nenhum serviço pago é obrigatório.
"""

import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger("aurimetrics.email")


def url_base():
    return os.environ.get("AURIMETRICS_URL_BASE",
                          "http://127.0.0.1:8080").rstrip("/")


def _mascarar(email):
    nome, _, dominio = str(email).partition("@")
    return (nome[:1] + "***@" + dominio) if dominio else "***"


def enviar_email(destinatario, assunto, texto, anexo=None):
    """Envia um e-mail em texto puro. Devolve True se saiu.

    anexo: tupla (nome_arquivo, bytes, tipo_mime) ou None.
    Falha de envio nunca derruba quem chamou: registra o motivo de
    forma genérica (sem destinatário completo nem conteúdo) e
    devolve False.
    """
    host = os.environ.get("SMTP_HOST", "").strip()
    if not host:
        logger.info("Envio de e-mail desligado (SMTP_HOST não definido);"
                    " mensagem para %s não enviada.", _mascarar(destinatario))
        return False
    porta = int(os.environ.get("SMTP_PORTA", "587"))
    usuario = os.environ.get("SMTP_USUARIO", "")
    senha = os.environ.get("SMTP_SENHA", "")
    remetente = os.environ.get("SMTP_REMETENTE", usuario)
    mensagem = EmailMessage()
    mensagem["From"] = remetente
    mensagem["To"] = destinatario
    mensagem["Subject"] = assunto
    mensagem.set_content(texto)
    if anexo is not None:
        nome_arquivo, conteudo, tipo = anexo
        tipo_principal, _, subtipo = tipo.partition("/")
        mensagem.add_attachment(conteudo, maintype=tipo_principal,
                                subtype=subtipo or "octet-stream",
                                filename=nome_arquivo)
    try:
        with smtplib.SMTP(host, porta, timeout=20) as servidor:
            if os.environ.get("SMTP_TLS", "1") == "1":
                servidor.starttls()
            if usuario:
                servidor.login(usuario, senha)
            servidor.send_message(mensagem)
    except Exception:
        logger.exception("Falha ao enviar e-mail para %s",
                         _mascarar(destinatario))
        return False
    logger.info("E-mail enviado para %s", _mascarar(destinatario))
    return True


def enviar_convite(email, empresa_nome, papel, token):
    """Convite para entrar na empresa. O link vale uma única vez."""
    nomes_papel = {"dono": "dono", "membro": "membro", "leitor": "leitor"}
    link = f"{url_base()}/?convite={token}"
    texto = (
        f"Olá!\n\n"
        f"Você foi convidado(a) para entrar na empresa {empresa_nome} "
        f"no Aurimetrics, com acesso de {nomes_papel.get(papel, papel)}.\n\n"
        f"Para aceitar, abra o link abaixo e crie a sua senha. "
        f"O link vale por 7 dias e só pode ser usado uma vez:\n\n"
        f"{link}\n\n"
        f"Se você não esperava este convite, ignore esta mensagem.\n\n"
        f"Aurimetrics"
    )
    return enviar_email(email, f"Convite para {empresa_nome} no Aurimetrics",
                        texto)


def enviar_recuperacao_senha(email, token):
    """Link de redefinição de senha, válido por 1 hora, uso único."""
    link = f"{url_base()}/?recuperar={token}"
    texto = (
        "Olá!\n\n"
        "Recebemos um pedido para redefinir a senha da sua conta no "
        "Aurimetrics.\n\n"
        "Para criar uma senha nova, abra o link abaixo. Ele vale por "
        "1 hora e só pode ser usado uma vez:\n\n"
        f"{link}\n\n"
        "Se não foi você que pediu, ignore esta mensagem: a sua senha "
        "continua a mesma.\n\n"
        "Aurimetrics"
    )
    return enviar_email(email, "Redefinir a senha do Aurimetrics", texto)
