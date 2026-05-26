# Macro Scripts

Este repositorio contem dois scripts Python para automacao local de mouse e teclado.

## Arquivos

### `recorder.py`

Gravador e reprodutor de macros de mouse.

Funcionalidades:

- grava movimentos, cliques e rolagens do mouse;
- reproduz os eventos gravados;
- permite definir quantidade de repeticoes;
- usa atalhos globais:
  - `F1`: iniciar/parar gravacao;
  - `F2`: iniciar/parar reproducao;
  - `ESC`: sair;
- possui interface no terminal com status, contagem de eventos e repeticao atual;
- inclui pequenas variacoes de movimento/clique para humanizacao.

Execucao:

```powershell
python recorder.py
```

### `controlador.py`

Aplicacao com interface grafica para executar uma macro de teclado no padrao `R -> 1`.

Funcionalidades:

- inicia a macro com `F1` e para com `F2`;
- envia a tecla `R`, aguarda um intervalo randomico e depois envia a tecla `1`;
- repete o ciclo com delay configuravel;
- permite configurar, pela interface, os parametros de humanizacao:
  - pausa antes da acao;
  - intervalo entre `R` e `1`;
  - tempo segurando cada tecla;
  - pausa depois da tecla;
  - delay do ciclo;
  - jitter do ciclo;
  - tempo ativo antes da pausa;
  - duracao da pausa;
  - experiencia adicionada por combo;
- realiza pausas automaticas apos um periodo ativo randomico;
- exibe metricas em tempo real:
  - status;
  - quantidade de combos `R+1` executados;
  - valor acumulado de `experiencia`;
  - logs recentes;
- permite salvar e carregar configuracoes em `r1_macro_config.json`.

Execucao:

```powershell
python controlador.py
```

Atalhos globais:

- `F1`: iniciar;
- `F2`: parar;
- `ESC`: sair.

## Requisitos

- Python 3 instalado.
- Dependencias Python:
  - `pynput`;
  - `rich`, usado pelo `mouse_macro.py`.

Os scripts tentam instalar automaticamente as dependencias ausentes usando `pip`.

Instalacao manual, caso prefira:

```powershell
python -m pip install pynput rich
```

## Observacoes de uso

- As automacoes enviam entradas reais de teclado e mouse para a janela ativa do sistema.
- Antes de iniciar uma macro, deixe a aplicacao alvo em foco.
- Para interromper rapidamente:
  - use `F2` para parar a execucao atual;
  - use `ESC` para sair do script.
- Use com cuidado em formularios, editores, jogos ou sistemas onde teclas e cliques possam executar acoes irreversiveis.

## Estrutura esperada

```text
.
|-- recorder.py
|-- controlador.py
|-- README.md
```
