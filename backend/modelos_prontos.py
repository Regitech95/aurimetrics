"""Planilhas-modelo prontas para baixar, uma por área.

Cada arquivo traz as colunas do modelo (obrigatórias primeiro),
duas linhas de exemplo claramente marcadas para apagar, e uma aba de
instruções. Assim a empresa começa do formato certo em vez de montar
a planilha do zero e errar o nome da coluna.
"""

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from modelos import MODELOS

# Linhas de exemplo por modelo, na ordem das colunas definidas em
# modelos.py. São exemplos de preenchimento, para apagar antes de usar.
EXEMPLOS = {
    "vendas": [
        ["05/01/2026", "Camiseta básica", "Vestuário", "Ana", "Sudeste",
         3, 179.70, 90.00, "Loja Alfa", "10:30", "Loja física"],
        ["12/01/2026", "Tênis corrida", "Calçados", "Bruno", "Sul",
         1, 349.90, 180.00, "Mercado Beta", "15:45", "WhatsApp"],
    ],
    "contabilidade": [
        ["05/01/2026", "Honorários cliente A", "Serviços", "Receita", 4500.00],
        ["10/01/2026", "Aluguel do escritório", "Estrutura", "Despesa", 1800.00],
    ],
    "advocacia": [
        ["1001234-56.2026", "Empresa Alfa", "Cível", "Em andamento",
         "20/02/2026", 12000.00],
        ["1002345-67.2026", "João Silva", "Trabalhista",
         "Aguardando audiência", "05/03/2026", 6500.00],
    ],
    "financeiro": [
        ["10/02/2026", "Mensalidade cliente A", "Clientes", "Receber",
         2500.00, "Pendente", "Cliente A", ""],
        ["15/02/2026", "Aluguel", "Estrutura", "Pagar", 1800.00,
         "Pago", "Imobiliária Central", "14/02/2026"],
    ],
    "estoque": [
        ["Camiseta básica", "Vestuário", 120, 30, 25.00,
         "Confecção Sul", 59.90, "20/01/2026"],
        ["Tênis corrida", "Calçados", 18, 20, 180.00,
         "Esporte Total", 349.90, "25/01/2026"],
    ],
    "rh": [
        ["Ana Souza", "Comercial", "Vendedora", "10/01/2025", 3200.00, "Ativo"],
        ["Bruno Lima", "Comercial", "Gerente", "15/03/2024", 7500.00, "Ativo"],
    ],
    "marketing": [
        ["05/01/2026", "Verão 2026", "Instagram", 800.00, 2400, 96, 5200.00],
        ["12/01/2026", "Busca marca", "Google", 600.00, 1500, 75, 4300.00],
    ],
    "atendimento": [
        ["05/01/2026", "Loja Alfa", "WhatsApp", "Ana", "Dúvida de produto",
         "Resolvido", 0.5, 5],
        ["06/01/2026", "Mercado Beta", "E-mail", "Bruno", "Troca",
         "Resolvido", 4, 4],
    ],
}

CABECALHO_FUNDO = PatternFill("solid", fgColor="0A2342")
CABECALHO_FONTE = Font(name="Calibri", bold=True, color="FFFFFF")
TITULO_FONTE = Font(name="Calibri", bold=True, size=14, color="0A2342")


def gerar_planilha_modelo(modelo_id):
    """Devolve os bytes do .xlsx modelo da área, ou None se não existe."""
    modelo = MODELOS.get(modelo_id)
    if modelo is None:
        return None
    colunas = list(modelo["colunas"].values())
    livro = Workbook()

    aba = livro.active
    aba.title = "Planilha"
    for indice, coluna in enumerate(colunas, start=1):
        celula = aba.cell(row=1, column=indice, value=coluna["rotulo"])
        celula.fill = CABECALHO_FUNDO
        celula.font = CABECALHO_FONTE
        celula.alignment = Alignment(horizontal="center", vertical="center")
        aba.column_dimensions[get_column_letter(indice)].width = max(
            16, len(coluna["rotulo"]) + 4)
    aba.freeze_panes = "A2"
    for linha, exemplo in enumerate(EXEMPLOS.get(modelo_id, []), start=2):
        for indice, valor in enumerate(exemplo, start=1):
            if valor != "":
                aba.cell(row=linha, column=indice, value=valor)

    instrucoes = livro.create_sheet("Instruções")
    instrucoes.column_dimensions["A"].width = 110
    obrigatorias = [c["rotulo"] for c in colunas if c["obrigatoria"]]
    opcionais = [c["rotulo"] for c in colunas if not c["obrigatoria"]]
    linhas = [
        (f"Modelo Aurimetrics — {modelo['nome']}", True),
        (modelo["descricao"], False),
        ("", False),
        ("Como usar:", True),
        ("1. Apague as linhas de exemplo da aba Planilha.", False),
        ("2. Preencha uma linha para cada registro, sem mudar o nome "
         "das colunas da primeira linha.", False),
        ("3. Datas no formato dd/mm/aaaa e valores como 1.234,56.", False),
        ("4. Envie o arquivo no Aurimetrics escolhendo este mesmo modelo.",
         False),
        ("", False),
        ("Colunas obrigatórias: " + ", ".join(obrigatorias), False),
        ("Colunas opcionais (enriquecem o relatório): "
         + (", ".join(opcionais) if opcionais else "nenhuma"), False),
    ]
    for numero, (texto, titulo) in enumerate(linhas, start=1):
        celula = instrucoes.cell(row=numero, column=1, value=texto)
        if titulo:
            celula.font = TITULO_FONTE
        celula.alignment = Alignment(wrap_text=True, vertical="top")

    buffer = io.BytesIO()
    livro.save(buffer)
    return buffer.getvalue()


def nome_arquivo_modelo(modelo_id):
    return f"modelo-aurimetrics-{modelo_id}.xlsx"
