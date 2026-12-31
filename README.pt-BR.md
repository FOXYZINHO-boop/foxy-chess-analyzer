# Foxy Chess Analyzer

**Um aplicativo desktop gratuito, leve e offline para revisar suas partidas de xadrez com Stockfish 19.**

> 🇺🇸 **[Read in English (README.md)](README.md)**  ·  📋 **[Histórico de versões / Changelog (v1.0.0 → v2.4.3)](CHANGELOG.md)**

> **Licença Open-Source (GPLv3):** O Foxy Chess Analyzer é **software livre e de código aberto** sob a **[GNU General Public License v3.0 (GPLv3)](LICENSE)**, garantindo total compatibilidade de licença com o Stockfish e o `python-chess`. Créditos e avisos de terceiros estão em [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).

![Foxy Chess Analyzer — Revisão de Partida](docs/screenshots/game_review.png)

## Qual é a intenção deste projeto?

Acreditamos que estudar suas próprias partidas de xadrez deve ser **gratuito, rápido e sem limites**. O **Foxy Chess Analyzer** é um aplicativo desktop **independente e de código aberto (GPLv3)** feito para qualquer jogador revisar suas partidas no próprio computador — **sem assinatura, sem limite diário de revisões, sem anúncios e sem depender de serviços pagos**.

> **Aviso importante:** O Foxy Chess Analyzer é uma alternativa independente inspirada na experiência moderna de revisão de partidas. **Não** temos nenhuma afiliação oficial com o Chess.com e **não** reproduzimos seu algoritmo proprietário — todas as classificações, precisões e explicações são calculadas localmente pelo nosso próprio motor de revisão (`foxy/review/`). Este aplicativo é exclusivo para **estudo e revisão de partidas já encerradas**, nunca para uso durante partidas em andamento.

---

## Novidades e Recursos

- **Interface Escura Premium Redesenhada:** Visual escuro refinado, limpo e confortável para longas sessões de estudo, com leitura clara da barra de avaliação e controles intuitivos.
- **6 Idiomas Integrados:** **English** (padrão na primeira abertura), **Português**, **Español**, **Русский**, **简体中文** e **العربية** (com suporte completo a layout da direita para a esquerda / RTL). Troque de idioma quando quiser direto no app.
- **5 Conjuntos de Peças e 5 Temas de Tabuleiro:** Personalize o visual no seletor **Tabuleiro e Peças** com prévia ao vivo — 5 conjuntos de peças (**Classic cburnett**, **Neo Tournament**, **Carved Wood**, **Minimalist Modern**, **Editorial Ink**) e 5 temas de cores (**Classic Wood**, **Tournament Green**, **Ocean Slate**, **Walnut Dark**, **Obsidian Night**).
- **Raposinha Coach + Tentativa às Cegas (100% Offline):** Mascote raposinha com 4 expressões (*feliz, tranquila, pensativa, surpresa*) explicando cada lance de forma concreta (mostrando inclusive a refutação do adversário) nos 6 idiomas — com **tentativa às cegas** que oculta o melhor lance, a seta verde e o motor até você tentar ou clicar em **Revelar solução**.
- **Foxy Game Rating V2 (100% Offline):** Estimativas estatísticas independentes de rating por partida com intervalos de incerteza calibrados para Brancas e Pretas em `bullet`, `blitz`, `rapid` e `classical` — alimentadas por um modelo compacto em Python puro (Hybrid Poly-Ridge + GBDT raso, 41 variáveis individuais calibradas em 1.280 partidas com Stockfish 19), compatível automaticamente com partidas já salvas no SQLite.
- **10 Badges Vetoriais Redesenhados:** Novos ícones circulares SVG de alto contraste para Brilhante (`!!`), Ótimo (`!`), Melhor (`★`), Excelente, Bom, Livro, Imprecisão (`?!`), Erro (`?`), Perdido (`×`) e Erro grave (`??`), nítidos em qualquer tamanho.
- **Pacotes de Sons de Madeira (Novo Limpo vs. Clássico Antigo):** Novos sons de madeira limpos sem chiado preservando o pacote antigo intacto — alternáveis em Configurações (incluindo seletor independente de **Som de captura: Novo vs. Antigo**, volume, mudo e botões de teste).
- **Árvore de Variantes Multinível Persistida e PGN Completo:** Explore variantes irmãs ilimitadas e subvariantes aninhadas diretamente no tabuleiro, promova ou exclua ramos pelo menu de contexto sem alterar a linha principal nem o cache do Game Review, com salvamento automático no SQLite e exportação/reimportação completa em PGN `( ... )` (`Ctrl+S`).
- **Treinador de Erros com Repetição Espaçada (`Ctrl+M`):** Pratique seus próprios erros graves, erros e lances perdidos com **repetição espaçada (SRS / SM-2)**, **filtros por tema tático**, priorização de exercícios vencidos, dicas, solução e sequência de acertos.
- **Evolução da Precisão e Estatísticas (`Ctrl+T`):** Acompanhe sua **evolução da precisão ao longo do tempo** em gráfico interativo com **filtros por data** (*7d / 30d / 90d / 1 ano / Todo o período*), precisão por fase (**Abertura / Meio-jogo / Final**), qualidade dos lances e aberturas mais jogadas.
- **Barra e Gráfico de Avaliação Interativos:** Clique no gráfico ou nas pílulas de classificação para saltar direto aos lances decisivos.
- **Explicações Táticas Locais (sem IA paga):** Identifica garfos, cravadas, espetos, ataques/xeques descobertos, desvio/sobrecarga, eliminação do defensor, peças presas, peças penduradas (com SEE real), peões passados e mates forçados.
- **Importação Prática e Histórico Local:** Partida de exemplo em 1 clique (*Opera Game*), aba **Colar PGN**, importação pública da API do **Lichess (`Ctrl+L`)** (por usuário ou URL/ID da partida, sem login), importação pública do **Chess.com (`Ctrl+I`)** (sem pedir senha), editor visual de posições (FEN), exportação de PGN anotado, base com **3.865 aberturas ECO** e banco local SQLite.

---

## Como instalar (sem precisar saber programação — Windows)

Você **não** precisa instalar Python nem digitar comandos para usar o Foxy:

1. Acesse a aba **[Último Release](https://github.com/FOXYZINHO-boop/foxy-chess-analyzer/releases/latest)** do repositório e baixe o arquivo **`FoxyChessAnalyzer-Windows.zip`**.
2. Clique com o botão direito no arquivo `.zip` baixado e escolha **Extrair tudo…**.
3. Abra a pasta extraída e dê dois cliques em **`FoxyChessAnalyzer.exe`** — o Stockfish 19, os 5 conjuntos de peças, os sons de madeira e o livro de aberturas já vêm prontos dentro!

> *Sobre o aviso do Windows Defender (SmartScreen):* Como este é um projeto gratuito da comunidade sem certificado pago de assinatura de código, o Windows pode exibir "O Windows protegeu o computador" na primeira abertura. Basta clicar em **Mais informações → Executar assim mesmo**.

---

## Como usar o aplicativo (passo a passo)

1. **Escolha seu idioma e abra o Guia Rápido:** Na primeira execução o app abre em inglês — você pode mudar para **Português** (ou qualquer um dos 6 idiomas) diretamente no menu, e clicar no **ícone de livro** na barra superior sempre que quiser rever o Guia Rápido integrado.
2. **Testar em 1 clique:** Clique em **Exemplo** na barra superior para abrir a clássica *Opera Game* (Paul Morphy, 1858) e clique em **Analisar partida**.
3. **Revisar uma partida sua:**
   - **Colando o PGN:** Clique em **Colar PGN**, cole o texto PGN copiado do Chess.com/Lichess e clique em **Carregar e analisar**.
   - **Puxando direto do Lichess (`Ctrl+L`):** Clique em **Lichess**, digite qualquer nome de usuário público ou cole a URL/ID de uma partida (sem precisar de login), filtre por ritmo/resultado e dê dois cliques para importar.
   - **Puxando direto do Chess.com (`Ctrl+I`):** Clique em **Chess.com**, digite seu nome de usuário público (**nunca pedimos sua senha!**), escolha o mês e dê dois cliques na partida desejada.
4. **Personalizar tabuleiro, peças e sons:**
   - Alterne entre os **5 conjuntos de peças** e **5 temas de cores do tabuleiro** (Classic Wood, Tournament Green, Ocean Slate, Walnut Dark e Obsidian Night) pelo seletor **Tabuleiro e Peças**.
   - Ajuste o volume ou silencie os **sons de madeira** nos controles de áudio.
5. **Explorar a revisão e treinar:**
   - Use as setas do teclado (`←` `→` `Home` `End`), clique na lista de lances ou passe o mouse/clique no **gráfico de avaliação**.
   - Jogue lances fora da linha principal (ou dentro de variantes existentes) direto no tabuleiro para criar **árvores de variantes multinível** sem perder a partida ou a análise; clique com o botão direito em variantes para promover ou excluir ramos, clique em **Voltar à linha principal** quando quiser e exporte o PGN completo com `Ctrl+S`.
   - Abra **Erros (`Ctrl+M`)** para treinar seus próprios erros em flashcards, ou **Estatísticas (`Ctrl+T`)** para ver sua precisão por fase e aberturas favoritas.
   - Clique em qualquer pílula de classificação (ex.: **Erro grave**, **Ótimo**, **Brilhante**) para pular direto aos lances daquela categoria.
   - Passe o mouse sobre qualquer lance da tabela para ler a explicação tática.
   - **Desenhar setas de estudo:** clique com o **botão direito** e arraste no tabuleiro (cavalos fazem **seta em L** automaticamente!). Segure `Ctrl` (azul), `Shift` (verde) ou `Alt` (vermelho) para mudar a cor.
   - Pressione `F` para inverter o tabuleiro, `Espaço` para pausar/retomar análise ao vivo, `Ctrl+,` para ajustar profundidade/threads/sons e `F1` para ver todos os atalhos.
6. **Histórico automático:** Toda partida analisada é salva no banco local (SQLite). Ao abrir novamente a mesma partida, a revisão carrega instantaneamente sem rodar o Stockfish de novo.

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
- **Executável pronto só para Windows:** o `.zip` pronto é para Windows 10/11 (64-bit). No Linux e macOS, o app funciona rodando via Python 3.12.
- **Apenas estudo e revisão:** o app não tem modo para jogar contra o computador e nunca deve ser usado em partidas em andamento.
- **Critérios próprios:** a precisão estimada e os ícones de cada lance usam nosso algoritmo próprio e podem divergir dos resultados de outros sites.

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

- **Licença do Foxy Chess Analyzer (código e ativos originais):** **GNU General Public License v3.0 (GPLv3)** ([`LICENSE`](LICENSE)). Software livre e de código aberto, totalmente compatível com Stockfish e `python-chess`.
- **Licenças de terceiros:** Stockfish (GPLv3 + `Copying.txt`), python-chess (GPLv3), PySide6 (LGPLv3), requests (Apache-2.0), peças cburnett (BSD/GPL/GFDL) e base ECO Lichess (CC0) permanecem sob suas respectivas licenças — detalhes em [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).
