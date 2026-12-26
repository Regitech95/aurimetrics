"""Segurança de conta do Aurimetrics: senha forte e 2FA.

Código de aplicativo autenticador no padrão aberto TOTP (RFC 6238):
o celular gera um código de 6 dígitos que muda a cada 30 segundos,
sem internet e sem serviço pago. Implementado só com a biblioteca
padrão (hmac/hashlib/base64), sem dependência nova.

O segredo do autenticador precisa ser recuperável pelo servidor
para conferir o código, então não pode virar hash como a senha.
Ele é guardado cifrado (cifrar-e-autenticar com HMAC-SHA256)
quando há chave no ambiente — AURIMETRICS_CHAVE_2FA, ou SECRET_KEY
se a primeira não estiver definida. Sem chave no ambiente (uso
local), o segredo fica legível no banco, marcado como "v0:"; em
produção, defina a chave antes de ativar e não a troque depois,
senão os códigos param de conferir. A chave nunca fica no código
nem no repositório.

Códigos de recuperação são diferentes: valem uma única vez e o
banco guarda só o resumo (hash) de cada um, como os tokens de
convite e de recuperação de senha.
"""

import base64
import hashlib
import hmac
import os
import secrets
import time
from urllib.parse import quote

PASSO_SEGUNDOS = 30
DIGITOS = 6
# Aceita o código do passo anterior e do seguinte, para o relógio
# do celular um pouco adiantado/atrasado não travar o dono.
JANELA_PASSOS = 1
QUANTIDADE_CODIGOS_RECUPERACAO = 8

_ALFABETO_RECUPERACAO = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

# ---------- Senha forte ----------

SENHA_MINIMA = 12
SENHA_MAXIMA = 128

# Senhas mais adivinhadas em vazamentos e tentativas automáticas.
# A conferência é local (sem custo e sem enviar a senha para fora):
# compara a forma normalizada, sem acento/caixa/pontuação, e também
# variações simples como "senha123" ou "futebol2026".
_SENHAS_COMUNS = {
    "123456", "1234567", "12345678", "123456789", "1234567890",
    "654321", "87654321", "111111", "000000", "121212", "112233",
    "123123", "123321", "qwerty", "qwerty123", "asdfgh", "zxcvbn",
    "abc123", "abcd1234", "senha", "senha123", "minhasenha",
    "password", "password123", "passw0rd", "admin", "admin123",
    "administrador", "usuario", "login123", "teste123", "mudar123",
    "brasil", "brasil123", "futebol", "flamengo", "corinthians",
    "palmeiras", "saopaulo", "santos123", "gremio123", "amor123",
    "teamo123", "deus123", "jesus123", "familia", "felicidade",
    "aurimetrics", "skyauri", "empresa123", "bemvindo", "welcome123",
    "letmein", "monkey123", "dragon123", "sunshine", "iloveyou",
    "princess", "football", "baseball", "superman", "batman123",
}


def _normalizar_texto(valor):
    import unicodedata
    sem_acento = unicodedata.normalize("NFKD", str(valor or ""))
    sem_acento = "".join(c for c in sem_acento
                         if not unicodedata.combining(c))
    return "".join(c for c in sem_acento.lower() if c.isalnum())


def _tem_sequencia_ou_repeticao(normalizada):
    if len(set(normalizada)) <= 2:
        return True
    sequencias = ("0123456789", "9876543210",
                  "abcdefghijklmnopqrstuvwxyz",
                  "zyxwvutsrqponmlkjihgfedcba", "qwertyuiop",
                  "asdfghjkl", "zxcvbnm")
    return any(normalizada[i:i + 6] in sequencia
               for sequencia in sequencias
               for i in range(max(0, len(normalizada) - 5)))


def validar_senha(senha, contexto=()):
    """Erro claro se a senha for fraca/comum; None se estiver boa.

    Regra: 12 a 128 caracteres e pelo menos três tipos entre
    minúscula, maiúscula, número e símbolo — ou uma frase longa de
    20+ caracteres com espaços (frase-senha). Senha comum, sequência
    óbvia, repetição ou senha contendo e-mail/nome/empresa é
    recusada com aviso, em vez de aceitar calado.
    """
    if not isinstance(senha, str):
        return (f"A senha precisa ter pelo menos {SENHA_MINIMA} "
                "caracteres. Use uma frase que só você sabe, com "
                "números ou símbolos no meio.")
    if len(senha) > SENHA_MAXIMA:
        return f"A senha pode ter no máximo {SENHA_MAXIMA} caracteres."
    # Senha comum avisa como comum mesmo se também for curta/fraca:
    # é o aviso que faz a pessoa trocar de verdade.
    normalizada = _normalizar_texto(senha)
    base_sem_numeros = normalizada.rstrip("0123456789")
    if (normalizada in _SENHAS_COMUNS
            or base_sem_numeros in _SENHAS_COMUNS
            or _tem_sequencia_ou_repeticao(normalizada)):
        return ("Essa senha é muito comum e fácil de adivinhar. "
                "Escolha outra, que você não use em nenhum outro "
                "site.")
    if len(senha) < SENHA_MINIMA:
        return (f"A senha precisa ter pelo menos {SENHA_MINIMA} "
                "caracteres. Use uma frase que só você sabe, com "
                "números ou símbolos no meio.")
    tipos = sum((
        any(c.islower() for c in senha),
        any(c.isupper() for c in senha),
        any(c.isdigit() for c in senha),
        any(not c.isalnum() and not c.isspace() for c in senha),
    ))
    frase_longa = len(senha) >= 20 and " " in senha.strip()
    if tipos < 3 and not frase_longa:
        return ("A senha está fraca: misture pelo menos três tipos "
                "entre letras minúsculas, maiúsculas, números e "
                "símbolos — ou use uma frase longa com espaços.")
    trechos = set()
    for item in contexto or ():
        texto = str(item or "")
        # E-mail inteiro, parte antes do @, domínio e cada palavra do
        # nome/empresa: "Ana-alfa-123" não pode passar.
        candidatos = [texto, texto.split("@")[0]]
        candidatos += texto.replace("@", " ").replace(".", " ").split()
        for candidato in candidatos:
            trecho = _normalizar_texto(candidato)
            if len(trecho) >= 4:
                trechos.add(trecho)
    if any(trecho in normalizada for trecho in trechos):
        return ("A senha não pode conter seu e-mail, seu nome ou "
                "o nome da empresa. Escolha outra.")
    return None


def gerar_segredo():
    """Segredo novo do autenticador, em base32 (20 bytes)."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def segredo_formatado(segredo):
    """Segredo em grupos de 4, para digitar no aplicativo à mão."""
    return " ".join(segredo[i:i + 4] for i in range(0, len(segredo), 4))


def endereco_autenticador(segredo, email, emissor="Aurimetrics"):
    """Endereço otpauth:// que o aplicativo autenticador entende."""
    rotulo = quote(f"{emissor}:{email}")
    return (f"otpauth://totp/{rotulo}?secret={segredo}"
            f"&issuer={quote(emissor)}&digits={DIGITOS}"
            f"&period={PASSO_SEGUNDOS}")


def _codigo_do_passo(segredo, passo):
    # Base32 sem o preenchimento "=": completa para decodificar.
    preenchido = segredo + "=" * (-len(segredo) % 8)
    chave = base64.b32decode(preenchido)
    resumo = hmac.new(chave, passo.to_bytes(8, "big"),
                      hashlib.sha1).digest()
    deslocamento = resumo[-1] & 0x0F
    numero = int.from_bytes(resumo[deslocamento:deslocamento + 4],
                            "big") & 0x7FFFFFFF
    return str(numero % (10 ** DIGITOS)).zfill(DIGITOS)


def codigo_atual(segredo, momento=None):
    """Código válido agora (usado nos testes e na conferência)."""
    if momento is None:
        momento = time.time()
    return _codigo_do_passo(segredo, int(momento) // PASSO_SEGUNDOS)


def conferir_codigo(segredo, codigo, momento=None):
    """Devolve o passo (contador) do código se ele conferir, ou None.

    Devolver o passo permite ao banco recusar o mesmo código duas
    vezes dentro da janela de validade (replay).
    """
    if not isinstance(codigo, str):
        return None
    codigo = codigo.strip().replace(" ", "")
    if len(codigo) != DIGITOS or not codigo.isdigit():
        return None
    if momento is None:
        momento = time.time()
    passo_atual = int(momento) // PASSO_SEGUNDOS
    for passo in range(passo_atual - JANELA_PASSOS,
                       passo_atual + JANELA_PASSOS + 1):
        if hmac.compare_digest(_codigo_do_passo(segredo, passo), codigo):
            return passo
    return None


def gerar_codigos_recuperacao():
    """Códigos de recuperação novos, para mostrar uma única vez."""
    codigos = []
    for _ in range(QUANTIDADE_CODIGOS_RECUPERACAO):
        bruto = "".join(secrets.choice(_ALFABETO_RECUPERACAO)
                        for _ in range(12))
        codigos.append(f"{bruto[:4]}-{bruto[4:8]}-{bruto[8:]}")
    return codigos


def normalizar_codigo_recuperacao(codigo):
    if not isinstance(codigo, str):
        return ""
    return "".join(c for c in codigo.upper() if c.isalnum())


def hash_codigo_recuperacao(codigo):
    normalizado = normalizar_codigo_recuperacao(codigo)
    return hashlib.sha256(normalizado.encode("utf-8")).hexdigest()


# ---------- Segredo guardado no banco ----------

def _chave_mestra():
    valor = (os.environ.get("AURIMETRICS_CHAVE_2FA", "").strip()
             or os.environ.get("SECRET_KEY", "").strip())
    if not valor:
        return None
    return hashlib.sha256(valor.encode("utf-8")).digest()


def _fluxo(chave, nonce, tamanho):
    saida = b""
    contador = 0
    while len(saida) < tamanho:
        saida += hmac.new(chave, nonce + contador.to_bytes(4, "big"),
                          hashlib.sha256).digest()
        contador += 1
    return saida[:tamanho]


def guardar_segredo(segredo):
    """Texto para gravar no banco: cifrado se houver chave no ambiente."""
    mestra = _chave_mestra()
    if mestra is None:
        return "v0:" + segredo
    chave_cifra = hmac.new(mestra, b"aurimetrics-2fa-cifra",
                           hashlib.sha256).digest()
    chave_mac = hmac.new(mestra, b"aurimetrics-2fa-mac",
                         hashlib.sha256).digest()
    nonce = secrets.token_bytes(16)
    claro = segredo.encode("ascii")
    fluxo = _fluxo(chave_cifra, nonce, len(claro))
    cifrado = bytes(a ^ b for a, b in zip(claro, fluxo))
    etiqueta = hmac.new(chave_mac, nonce + cifrado,
                        hashlib.sha256).digest()
    codificar = lambda dados: base64.urlsafe_b64encode(dados).decode("ascii")
    return f"v1:{codificar(nonce)}:{codificar(cifrado)}:{codificar(etiqueta)}"


def ler_segredo(guardado):
    """Segredo de volta, ou None se não der para ler (chave trocada etc.)."""
    if not isinstance(guardado, str):
        return None
    if guardado.startswith("v0:"):
        return guardado[3:]
    if not guardado.startswith("v1:"):
        return None
    mestra = _chave_mestra()
    if mestra is None:
        return None
    try:
        _, nonce_b64, cifrado_b64, etiqueta_b64 = guardado.split(":")
        decodificar = lambda texto: base64.urlsafe_b64decode(
            texto.encode("ascii"))
        nonce = decodificar(nonce_b64)
        cifrado = decodificar(cifrado_b64)
        etiqueta = decodificar(etiqueta_b64)
    except Exception:
        return None
    chave_mac = hmac.new(mestra, b"aurimetrics-2fa-mac",
                         hashlib.sha256).digest()
    esperada = hmac.new(chave_mac, nonce + cifrado,
                        hashlib.sha256).digest()
    if not hmac.compare_digest(etiqueta, esperada):
        return None
    chave_cifra = hmac.new(mestra, b"aurimetrics-2fa-cifra",
                           hashlib.sha256).digest()
    fluxo = _fluxo(chave_cifra, nonce, len(cifrado))
    return bytes(a ^ b for a, b in zip(cifrado, fluxo)).decode("ascii")
