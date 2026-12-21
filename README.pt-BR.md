# Foxy Chess Analyzer

**Um aplicativo desktop gratuito, leve e offline para revisar suas partidas de xadrez com Stockfish 19.**

> 🇺🇸 **[Read in English (README.md)](README.md)**

![Foxy Chess Analyzer — Revisão de Partida](docs/screenshots/game_review.png)

## Qual é a intenção deste projeto?

Acreditamos que estudar suas próprias partidas de xadrez deve ser **gratuito, rápido e sem limites**. O **Foxy Chess Analyzer** é um projeto **open source independente** feito para qualquer jogador revisar suas partidas no próprio computador — **sem assinatura, sem limite diário de revisões, sem anúncios e sem depender de serviços pagos**.

> **Aviso importante:** O Foxy Chess Analyzer é uma alternativa open source independente inspirada na experiência moderna de revisão de partidas. **Não** temos nenhuma afiliação oficial com o Chess.com e **não** reproduzimos seu algoritmo proprietário — todas as classificações, precisões e explicações são calculadas localmente pelo nosso próprio motor aberto (`foxy/review/`). Este aplicativo é exclusivo para **estudo e revisão de partidas já encerradas**, nunca para uso durante partidas em andamento.

---

## Como instalar (sem precisar saber programação — Windows)

Você **não** precisa instalar Python nem digitar comandos para usar o Foxy:

1. Acesse a aba **[Releases](https://github.com/FOXYZINHO-boop/foxy-chess-analyzer/releases)** do repositório e baixe o arquivo **`FoxyChessAnalyzer-Windows.zip`**.
2. Clique com o botão direito no arquivo `.zip` baixado e escolha **Extrair tudo…**.
3. Abra a pasta extraída e dê dois cliques em **`FoxyChessAnalyzer.exe`** — o Stockfish 19, as peças, os sons e o livro de aberturas já vêm prontos dentro!

> *Sobre o aviso do Windows Defender (SmartScreen):* Como este é um projeto gratuito de código aberto sem certificado comercial pago, o Windows pode exibir "O Windows protegeu o computador" na primeira abertura. Basta clicar em **Mais informações → Executar assim mesmo**.

---

## Como usar o aplicativo (passo a passo)

1. **Testar em 1 clique:** Clique em **Exemplo** na barra superior para abrir a clássica *Opera Game* (Paul Morphy, 1858) e clique no botão laranja **Analisar partida**.
2. **Revisar uma partida sua:**
   - **Colando o PGN:** Clique na aba **Colar PGN** (ou no botão **Colar PGN** no topo), cole o texto PGN copiado do Chess.com/Lichess e clique em **Carregar e analisar**.
   - **Puxando direto do Chess.com:** Clique em **Chess.com**, digite seu nome de usuário público (**nunca pedimos sua senha!**), escolha o mês e dê dois cliques na partida desejada.
3. **Explorar a revisão:**
   - Use as setas do teclado (`←` `→` `Home` `End`), clique na lista de lances ou passe o mouse/clique no **gráfico de avaliação**.
   - Clique em qualquer pílula de classificação (ex.: **Erro grave**, **Ótimo**, **Brilhante**) para pular direto aos lances daquela categoria.
   - Passe o mouse sobre qualquer lance da tabela para ler a explicação tática.
   - **Desenhar setas de estudo:** clique com o **botão direito** e arraste no tabuleiro (cavalos fazem **seta em L** automaticamente!). Segure `Ctrl` (azul), `Shift` (verde) ou `Alt` (vermelho) para mudar a cor.
   - Pressione `F` para inverter o tabuleiro, `Espaço` para pausar/retomar análise ao vivo, `Ctrl+,` para ajustar profundidade/threads/sons e `F1` para ver todos os atalhos.
4. **Histórico automático:** Toda partida analisada é salva no banco local (SQLite). Ao abrir novamente a mesma partida, a revisão carrega instantaneamente sem rodar o Stockfish de novo.

---

## Como funciona a classificação dos lances?

O Foxy avalia cada lance usando **Probabilidade de Vitória (Expected Points)** combinada com **Stockfish 19 (MultiPV)**, **SEE real (avaliação estática de trocas)** e a **fase da partida** (*Abertura / Meio-jogo / Final*):

| Classificação | Símbolo | Significado |
| :--- | :---: | :--- |
| **Livro** | `B` | Lance teórico conhecido (base ECO com 3.865 aberturas, CC0) |
| **Brilhante** | `!!` | Sacrifício material genuíno (verificado por SEE e PV do Stockfish), superior às alternativas calmas |
| **Ótimo** | `!` | Lance único/crítico muito superior à 2ª melhor opção (filtrando recapturas triviais) |
| **Melhor** | `★` | Melhor lance do Stockfish ou perda `≤ 0,2%` |
| **Excelente** | `✓` | Perda de até `2%` de pontos esperados |
| **Bom** | `•` | Perda de até `5%` de pontos esperados |
| **Imprecisão** | `?!` | Perda entre `5%` e `10%` |
| **Erro** | `?` | Perda entre `10%` e `20%` |
| **Perdido** | `×` | Desperdiçou vitória clara (`≥ 72%`) ou mate forçado, mantendo posição ainda jogável (`≥ 44%`) |
| **Erro grave** | `??` | Perda acima de `20%` ou permitiu xeque-mate forçado |

As explicações táticas (garfo, cravada, espeto, ataque/xeque descoberto, desvio/sobrecarga, eliminação do defensor, peça pendurada, peão passado e mate) são detectadas de forma determinística pelo código. Quando não há motivo confirmado com segurança, o Foxy mostra honestamente a diferença de avaliação e a linha recomendada pelo Stockfish.

---

## Limitações atuais (transparência)

Queremos deixar claro o que o aplicativo ainda **não** faz:
- **Sem árvore de subvariantes:** ao testar um lance diferente da partida no tabuleiro, ele substitui o restante da linha na visualização atual (mas não apaga o histórico salvo no banco).
- **Importação direta do Lichess:** ainda não há botão direto para a API do Lichess — para partidas do Lichess, basta copiar o PGN e colar na aba **Colar PGN**.
- **Executável pronto só para Windows:** o `.zip` pronto é para Windows 10/11 (64-bit). No Linux e macOS, o app funciona rodando via Python 3.12.
- **Apenas estudo e revisão:** o app não tem modo para jogar contra o computador e nunca deve ser usado em partidas em andamento.
- **Critérios próprios:** a precisão estimada e os ícones de cada lance usam nosso algoritmo aberto e podem divergir dos resultados de outros sites.

---

## Para desenvolvedores (rodar pelo código-fonte)

```powershell
git clone https://github.com/FOXYZINHO-boop/foxy-chess-analyzer.git
cd foxy-chess-analyzer
pip install -r requirements-dev.txt
python scripts/fetch_stockfish.py
python main.py
```

Rodar testes:
```powershell
$env:QT_QPA_PLATFORM="offscreen"
python -m pytest -q tests
```

Gerar pacote Windows:
```powershell
python scripts/build_windows.py
```

---

## Como contribuir e Licenças

Sugestões, correções, posições táticas de teste e traduções são muito bem-vindas! Veja **[CONTRIBUTING.md](CONTRIBUTING.md)**.

- **Licença do projeto:** GPLv3 ([`LICENSE`](LICENSE)).
- **Licenças de terceiros:** Stockfish (GPLv3 + `Copying.txt`), python-chess (GPLv3), PySide6 (LGPLv3), peças cburnett e base ECO Lichess (CC0) — detalhes em [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).
