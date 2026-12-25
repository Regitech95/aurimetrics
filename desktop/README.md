# Aurimetrics no computador da empresa (desktop/local)

Opção para o cliente que prefere não usar o sistema pelo navegador
na internet: o **mesmo Aurimetrics** roda na própria máquina dele,
com os dados guardados no computador da empresa.

**Preço**: o uso pelo navegador já está incluso em todos os planos.
O desktop é **adicional pago e opcional**: implantação de
**R$ 297** (taxa única, instalação assistida) + **R$ 29/mês** sobre
o plano escolhido. Valores de referência, ajustáveis pelas
variáveis `DESKTOP_IMPLANTACAO` e `DESKTOP_ADICIONAL_MENSAL`
(ver `.env.example`); a assinatura registra o adicional ativo e o
total mensal em `GET /api/assinatura`.

## O que já está pronto

- `aurimetrics_desktop.py` — lançador local: sobe o sistema escutando
  **só em 127.0.0.1** (nenhum outro computador da rede alcança),
  abre a tela no navegador padrão e guarda os dados em
  `~/Aurimetrics/dados/aurimetrics.db` (pasta do usuário, separada do
  programa: atualizar o programa não apaga dado nenhum).
- `aurimetrics.spec` — empacotamento com PyInstaller para gerar a
  pasta do programa (`dist/Aurimetrics`), sem o cliente precisar
  instalar Python.
- A assinatura vale igual: teste grátis, plano e pausa funcionam do
  mesmo jeito que no portal.

## Como rodar sem empacotar (teste/demonstração)

```bash
pip install -r requirements.txt
python desktop/aurimetrics_desktop.py
```

## Como gerar o programa para o cliente (Windows)

Num computador Windows com Python:

```bash
pip install -r requirements.txt -r desktop/requirements-desktop.txt
pyinstaller desktop/aurimetrics.spec
```

O resultado fica em `dist/Aurimetrics/` — compacte a pasta e envie ao
cliente; ele descompacta e abre `Aurimetrics.exe`.

## O que ainda falta (não prometer ao cliente)

- **Instalador assinado**: o executável gerado não tem assinatura
  digital, então o Windows pode mostrar o aviso de "editor
  desconhecido" na primeira abertura. Assinatura de código é custo
  futuro (certificado pago), para quando houver receita.
- **Atualização automática**: hoje a atualização é manual (enviar a
  pasta nova; os dados ficam na pasta do usuário e são preservados).
- **Backup automático**: os dados são um arquivo só
  (`~/Aurimetrics/dados/aurimetrics.db`); oriente o cliente a copiar
  essa pasta para um pen drive/nuvem com frequência.
- **Uso por vários computadores ao mesmo tempo**: o modo local é
  para um computador. Equipe acessando junto pede o portal na
  internet (ou servidor na rede da empresa, etapa futura).
