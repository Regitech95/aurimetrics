# Empacotamento do Aurimetrics desktop com PyInstaller.
# Gera a pasta dist/Aurimetrics com o executável e os arquivos do
# sistema. Não é instalador assinado: ver desktop/README.md.
import os

raiz = os.path.dirname(os.path.abspath(SPEC))

a = Analysis(
    [os.path.join(raiz, "aurimetrics_desktop.py")],
    pathex=[os.path.join(raiz, "..", "backend")],
    datas=[
        (os.path.join(raiz, "..", "frontend"), "frontend"),
        (os.path.join(raiz, "..", "backend"), "backend"),
    ],
    hiddenimports=["app", "assinaturas", "banco", "contabilidade",
                   "planos", "email_envio", "google_sheets",
                   "exportacao", "modelos", "processamento",
                   "modelos_prontos", "relatorio", "analises",
                   "decisoes"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name="Aurimetrics", console=True,
)
colecao = COLLECT(exe, a.binaries, a.datas, name="Aurimetrics")
