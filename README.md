# 見えない連鎖を追え

**日本の自動車サプライチェーンの品質事故を、通常の検索と Microsoft Foundry IQ ナレッジグラフで調べる体験型デモ。**

北陸化成・富山工場で樹脂ロットに金属粉が混入。その樹脂は、どの部品を経由して、どの車種に搭載されたのか。架空の日本語文書15件に分散した証拠をつなぎます。企業・人物・製品・事故はすべて架空です。実際のリコール判断には使わないでください。

## デモを開く

[Azure 上のデモ](https://ca-web-xnyzhzg6maspe.bluemushroom-9697ef0d.japaneast.azurecontainerapps.io/)

- オープニングの「調査を開始する」で Q1 を実行。Esc で演出をスキップできます。
- **対決**: 通常検索とグラフ検索を並行実行。中央は実際に抽出されたグラフで、ズーム・ドラッグできます。
- **全問評価**: 固定した正解データと10問を照合。失敗したリクエストも分母に含みます。
- **なぜグラフか**: 得意領域だけでなく限界・比較条件を説明。
- **原本15文書**: 構成表、ロット記録、メール、議事録などを閲覧。検索結果の文書タイルからも原本を開けます。

費用保護のため、`AUTH_CLIENT_ID` を設定した環境では Microsoft Entra ID でサインインした `@microsoft.com`（`ALLOWED_EMAIL_DOMAIN`）のユーザーだけが利用できます。未設定の環境では、アクセス元を `DEMO_ALLOWED_CIDR` のネットワークに限定します。403 の場合は後述の「アクセス制御」を確認してください。不特定多数に公開する構成ではありません。

## 5分のデモシナリオ

### 1. 影響車種を調べる（Q1）

1. [デモを開き](https://ca-web-xnyzhzg6maspe.bluemushroom-9697ef0d.japaneast.azurecontainerapps.io/)、Esc でオープニングを閉じます。Esc では調査は実行されません。「調査を開始する」を押した場合は Q1 が自動実行されるので、その結果を使用できます。
2. **対決**画面で「通常検索 k」を **5（標準）** にし、その左の「調査する質問」入力欄に次の文字を入力して「調査」を押します。

   ```text
   北陸化成 富山工場の樹脂ロット異物混入（INC-2609）の影響を受ける可能性がある大和モビリティの車種はどれですか？
   ```

3. 左の **A 通常の検索**と右の **B ナレッジグラフ**の回答を見比べます。原本から確認する候補は **ソラリス**と**ミズホ**です。`L-2409-T → HX-220 → ECU-K5 → ソラリス` と、`L-2409-T → HX-220 → PCB-P2 → EWP-40 → ミズホ` の2経路が回答に含まれるかを見ます。これは部品構成上の影響可能性であり、対象ロットが実際にどの車両に搭載されたかの証明ではありません。
4. 左右の文書タイルの点灯は、それぞれが取得した文書を示します。タイルを押すと **原本 15 文書** に切り替わります。`d01`・`d03` で事故ロットと HX-220、`d04`・`d08`・`d06` でソラリス側、`d15`・`d05`・`d06` でミズホ側を照合します。右側に GQL と返却行が表示された場合は、それも原文・回答と照合してください。中央の点灯は返却ノードと生成回答による強調であり、実行経路の完全な再現ではありません。

**自動判定を見る場合:** 手入力して「調査」を押す代わりに、設問ボタン **Q1 影響車種の特定**を押します。質問文が入力され、そのまま実行されます。「自動判定」と「必要な根拠文書の取得率」が左右に表示されます。手入力では同じ文字列でもこれらは表示されず、設問ボタンに残った A/B の判定は以前の設問実行の結果です。

[k=5 の保存済み1試行](data/eval/results-final-top5.json)では、A は車種を「判断できない」と回答し、必要な6文書のうち1文書を取得して **不一致・17%**、B は2車種を回答し、必要な6文書すべてを取得して **一致・100%** でした。取得文書の総数は A が5、B が15です。これは一例であり、毎回同じ差が出る保証ではありません。取得率は必要文書を取得した割合で、回答の正しさそのものではありません。

### 2. 同じ質問で通常検索の取得数を増やす

**対決**に戻り、「通常検索 k」を **15（取得数を増やす対照）** に変更します。Q1 の質問文を入力欄に残して「調査」を押すか、自動判定を使う場合は **Q1 影響車種の特定**を再度押します。k=5 の結果を控えてから、左 A の回答・取得文書を比較し、設問ボタンで実行した場合は必要文書の取得率も比べます。右 B も再実行されますが、k の変更は通常検索の取得チャンク数にだけ適用されます。

画面で各1回確認した例では、A は k=5 で2車種を列挙できず、k=15 ではソラリスを回答項目に挙げた一方、ミズホは欠落と判定されました。必要文書の取得率は17%から100%になりましたが、取得しただけで回答が網羅されるわけではありません。再実行時は変わります。k は文書数ではなくチャンク数です。

### 3. 単一文書で答えられる質問と比べる（Q8）

「通常検索 k」を **5（標準）** に戻し、「調査する質問」に次を入力して「調査」を押します。自動判定を見たい場合は、代わりに **Q8 異物混入の確認日と場所**を押します。

```text
INC-2609 の異物混入はいつ、どの工場で確認されましたか？
```

左右の回答に **2026年9月14日・富山工場**があるか、`d01` を開いて確認します。保存済み1試行では両方式とも一致し、単一文書で足りる質問には通常検索も有効だと示せます。9月14日は**確認日**であり、混入した正確な日時ではありません。

### 別の問いで深掘りする

いずれも **対決**の「調査する質問」に表の質問文を入力して「調査」を押すか、対応する設問ボタンを押します。左 A と右 B の回答・取得文書を比較し、原本で確かめてください。

| 設問 | 入力する質問文 | 比較・確認するポイント |
|---|---|---|
| Q2 ミズホへの連鎖経路 | 汚染された樹脂ロット L-2409-T から、ハイブリッドSUV『ミズホ』に至るまでの部品の連鎖を順番に説明してください。 | `HX-220 → PCB-P2 → EWP-40 → ミズホ` の順序を比較。保存済みの k=5 試行では A は PCB-P2 を欠落し、B は経路が一致。`d03`・`d05`・`d06`・`d15` で確認。 |
| Q4 TSK の納入先 | TSK はどの会社にコネクタを納入していますか？すべて挙げてください。 | `TSK` / `東邦精密` / `東邦精密工業` を照合。保存済みの k=5 試行では A は信州センサーを欠落し、B は瀬戸内電装・南海ポンプ・信州センサーの3社を列挙。`d02`・`d04`・`d05`・`d09` で確認。 |
| Q3 採用部品の製造元 | 大和モビリティの車種に採用された ECU-K5、EWP-40、PS-7 の製造元をそれぞれ挙げてください。 | ECU-K5＝瀬戸内電装、EWP-40＝南海ポンプ、PS-7＝信州センサーを比較。保存済みの k=5 試行では両方式が一致。採用関係だけでは大和モビリティへの直接納入を証明できない。`d04`・`d05`・`d06`・`d09` で確認。 |
| Q7 カゼは影響を受けるか | 軽EV『カゼ』は INC-2609 の影響を受けますか？根拠とともに答えてください。 | 保存済みの k=5 試行では A は判断できないとし、B は確認できる搭載部品の範囲で対象外と回答。同じ北陸化成・富山工場という言葉でも、`d10` の内装材 HR-BIO3 は事故対象の HR-PBT9 と別。`d01`・`d02`・`d04`・`d06`・`d09` で照合し、未記載の部品まで安全と断定しない。 |

回答・GQL・自動判定は変動し、抽出漏れや誤りもあり得ます。Decision の推奨は比較方式を自動的に切り替えるものではなく、両方式とも実行されます。

## 構成と比較条件

```mermaid
flowchart LR
    Browser["日本語 SPA / D3"] --> App["Container Apps / FastAPI"]
    Docs["Blob: 日本語原本15件"] --> KS["Foundry IQ Knowledge Source"]
    Ontology["JSON-LD オントロジー"] --> KS
    KS --> Chunks["共通チャンクインデックス"]
    KS --> Graph["Entity Graph: 167 triples"]
    App --> A["A: hybrid + semantic ranker / k=5 or 15"]
    A --> Chunks
    App --> B["B: Knowledge Base retrieve"]
    B --> Plan["gpt-6.1-sol / 検索計画"]
    Plan --> Graph
    Plan --> Chunks
    A --> Answer["共通回答モデル gpt-6.2-sol"]
    B --> Answer
    App --> Decision["Decision 1.1: 方式推奨 / 根拠性推定"]
```

| 条件 | 通常検索 | ナレッジグラフ |
|---|---|---|
| 原本・埋め込み | 同じ15文書・同じ生成済みチャンクインデックス | 同左 |
| 検索 | キーワード＋ベクトル＋セマンティック再ランク | エージェント型の文書検索＋GQL＋来歴取得 |
| 取得範囲 | 上位5チャンク。画面で15に切り替え可能 | 複数回の検索。来歴取得1回あたり最大12、合計で15文書を取得する場合あり |
| 回答 | `gpt-6.2-sol`、共通の証拠限定プロンプト | 同左 |
| 追加モデル | 埋め込みモデル | 埋め込み＋`gpt-6.1-sol` による計画・GQL生成 |
| 採点・Decision | 共通 | 共通 |

**同一コスト・同一取得量の比較ではありません。** 追加の検索計画・検索回数・文脈量も改善要因です。通常検索の k=15 を対照として残しています。多段の通常 RAG、同一トークン予算、未知の評価データとの比較は未実施です。

### なぜ利用するのか

語彙の近さではなく、型を持った関係を照会し、複数文書をまたぐ経路・共通ノード・集合を扱いたい場合に有効です。GQL と抽出元チャンクを残せる点にも価値があります。一方、この15件規模では通常検索の取得数を増やす方法も比較対象になります。グラフ抽出・保守・追加モデルの費用に見合うかは、実データ規模で判断してください。

プレビューの抽出では企業名の別名が別ノードになることがあります。本デモは検索計画で部分一致と別名展開を行い、自動統合が完全であるかのようには扱いません。可変長パスが実行できないため、必要な1段・2段の構成関係を問い合わせます。抽出漏れ、誤った GQL、原文の陳腐化による誤答は起こり得ます。

### モデルの選択

- **最終回答**: `gpt-6.2-sol` / `2026-11-17` / DataZoneStandard。両方式で同一。
- **Foundry IQ 内部**: `gpt-6.1-sol` / `2026-09-29` / GlobalStandard。デプロイ時点の Knowledge Source / Knowledge Base API が `gpt-6.2-sol` を受理しないため、対応しているモデルを別途使用。
- **埋め込み**: `text-embedding-3-small` v1。
- **Microsoft Decision**: `Microsoft-Decision-1.1` v1 / GlobalStandard。Azure 上のデプロイ名は `decision-1-1`。

Decision は自由形式の目標を作成するモデルとしてではなく、「関係探索が必要か」「回答が取得証拠に裏付けられているか」という判定に利用します。返された確率は校正済みの正答確率ではありません。方式の推奨を表示しますが、比較画面では両方式を実行するため、推奨だけで費用が削減されるわけではありません。

### Azureアプリケーション アーキテクチャ タブ

画面の「Azureアプリケーション アーキテクチャ」タブでは、Azure のコンポーネントごとに目的、機能、主な設定を表示します。UI に入力した質問が、どのコンポーネントにどのメッセージとして送られ、そこで何が処理されて何のデータが作られ、次にどこへ送られるかをアニメーションで再生します。

| シナリオ | 内容 | 実測値の出どころ |
|---|---|---|
| B ナレッジグラフで質問 | `/api/ask/graph` → Entra ID → KB retrieve（IQ 内部: 計画 → GQL → グラフ索引 → 来歴取得）→ `gpt-6.2-sol` → 採点 → Decision → UI | アプリが呼んだ Azure API と、retrieve 応答の `activity` |
| A 通常検索で質問 | `/api/ask/search` → ハイブリッド検索（索引内でクエリをベクトル化）→ `gpt-6.2-sol` → 採点 → Decision → UI | アプリが呼んだ Azure API |
| Decision で方式を推薦 | `/api/route` → Decision | アプリが呼んだ Azure API |
| 取り込み / アプリ配布 | `azd provision` 後の [setup_knowledge.py](scripts/setup_knowledge.py)、`azd deploy` | 定義だけで再生 |

- 図・説明・各ステップは [architecture.json](data/architecture.json) にまとめています。`GET /api/architecture` は、この定義のリソース名やデプロイ名を実行環境の値に置き換えて返します。
- `/api/ask/*` と `/api/route` の応答には `calls` が含まれます。`calls` には、そのリクエストで実際に呼んだ Azure API の種別、パス（クエリを除く）、HTTP 状態、所要時間、送受信バイト数、再試行回数、トークンのキャッシュ利用が記録されます。認証ヘッダー、本文、`api-version` は含みません。対決画面で質問した直後、またはタブの「実リクエストで再生」を押すと、図にこの実測値が重ねて表示されます。対決画面の質問（「調査を開始する」で自動実行される Q1 を含む）が実行中にボタンを押すと、その完了を待ってから同じリクエストの実測値を再生します。全問評価の実行中は、評価が終わるまで再生できない旨を表示します。
- 「Foundry IQ 内部」と表示されるステップは、サービス内部の処理です。アプリから直接観測できるのは retrieve の総時間と `activity` の要約だけで、内部の個々の通信を計測しているわけではありません。
- [test_architecture.py](src/tests/test_architecture.py) は、次の不一致を検出します。図にないリソースが Bicep に宣言されている、または図にあるリソースが Bicep にない。ステップが参照する API ルートやコード断片が存在しない。コンポーネントがゾーンからはみ出している。

### データ取り込みプロセス タブ

「データ取り込みプロセス」タブ（[ingestion.html](src/app/static/ingestion.html)）では、原本の Markdown 15 文書をアニメーションで追跡します。どの Azure AI Search の機能でどう加工され、チャンク索引とグラフ索引（エンティティグラフ）に保存されたかを、次の 10 ステップで再生します。

原本 → Blob 投入 → ナレッジソース → インデクサー → 分割 → 埋め込み → トリプル抽出 → 索引へ投影 → グラフ構築 → 同期と KB

- 各ステップでは、使う機能、処理内容、デプロイ済みの実際の設定 JSON、取得元の REST 呼び出しを表示します。
- 追跡する文書を選ぶと、その文書のチャンクとトリプルが強調されます。`?doc=d05` のように URL で指定することもできます。
- 表示内容は、デプロイ済みサービスから取得した [snapshot.json](data/ingestion/snapshot.json) に基づきます。この中身は、ナレッジソース・データソース・スキルセット・インデクサー（実行結果を含む）・両索引の定義と全ドキュメントです。
- 埋め込みベクトルの棒グラフだけは実値ではない模式図です。
- スナップショットは、azd 環境で `python scripts\export_ingestion_snapshot.py` を実行すると再生成できます。この処理は読み取り専用です。環境固有のリソーストークンは `{token}` に置き換え、接続文字列とベクトル値は保存しません。
- `GET /api/ingestion` はスナップショットを返すと同時に、ローカルの原本とオントロジーとの照合結果（`checks`）を毎回計算して返します。照合する項目は次のとおりです。
  - チャンク本文が原本と一致する
  - デプロイ済みオントロジーの SHA-256 が [ontology.json](data/ontology.json) と一致する
  - 全トリプルが domain / range に適合する
  - 定義した関係がすべて抽出されている
  - インデクサーが失敗なく処理した
  - 全トリプルの来歴が原本に解決できる
  - 表記揺れで分かれたノードの組
  - 複数文書で裏付けられた事実の数
- 画面下部では、スナップショットとライブの `GET /api/graph`（グラフ索引）を（主語, 述語, 目的語, 文書）の多重集合で比較し、差分を表示します。原本の再取り込み後に差分が出た場合は、スナップショットを再生成してください。

## 評価と再検証

正解・許容表記・誤検出対象・必要な根拠文書は [ground_truth.json](data/eval/ground_truth.json) にあります。正解データは原本から作成した合成ベンチマークであり、独立した第三者によるラベル監査は未実施です。

過去の [k=5 結果](data/eval/results.json) と [k=15 結果](data/eval/results-top15.json) は、**旧設問・旧採点方式の参考記録**です。Q3 は「直接納入」を尋ねていましたが、南海ポンプの仕様書と車種構成表の採用関係だけでは大和モビリティへの直接納入を証明できません。また旧採点は本文中の否定された企業名も一致と見なしていました。旧 Q8 は確認日と混入した日時を区別していませんでした。そのため旧集計を現行の正答率や比較の証拠として使わないでください。

現在の Q3 は指定した採用部品の製造元を、Q8 は異物混入の確認日を問います。列挙問題は回答本文中の言及ではなく `answer_items` を照合し、Q2 は経路の順序も確認します。これは誤判定を減らすための機械的な目安であり、回答項目そのものの正確性や余分な回答、否定の意味を完全に検証するものではありません。実際に旧 Q8 を使った [監査時の試行](data/eval/results-audit.json) の Q10 グラフ回答は、調達先が一致しても、南海ポンプが HX-210 も調達したかのような原文にない主張を含んでいます。

最新の設定での [k=5・各問1試行の結果](data/eval/results-final-top5.json) では、10問の自動一致は通常検索6件、グラフ10件、Decision の方式推奨と想定の一致は9件でした。この試行の Q10 グラフ回答は、両社に共通する HX-220 の調達を挙げており、以前の HX-210 に関する誤断定は含みません。ただし、単一試行の文字列照合は正答率や誤りが今後発生しないことの証明ではありません。

- クエリ計画・回答は確率的です。結果は将来の正答率や一般的な優位性を保証しません。計画の指示はこのコーパスで調整しており、未知データでの汎化評価ではありません。
- 採点は許容文字列と回答項目内の禁止対象による簡易照合です。経路の順序も単純な文字列順であり、関係の正しさは原文と回答を人が再確認してください。
- 取得文書率は必要文書のうち取得できた割合であり、引用の正確性・回答の根拠性とは別です。
- 画面のトークン数は最終回答生成のみ。追加の計画、GQL生成、埋め込み、Decision は含みません。

```powershell
python -m pip install -r scripts\requirements.txt
python scripts\run_eval.py --trials 3 --top-k 5 --output data\eval\new-k5.json
python scripts\run_eval.py --trials 3 --top-k 15 --output data\eval\new-k15.json
```

エラーも不正解に含め、集計・UTC日時・使用モデル・回答・取得文書・GQL を保存します。グラフは Search の実サービスが抽出・照会した結果で、正解データから描画したものではありません。構築時に167トリプル、画面で75ノードを確認しました。再抽出時は数が変わる場合があります。

Docker ビルド中に [回帰テスト](src/tests/test_app.py) と [アーキテクチャ定義の整合テスト](src/tests/test_architecture.py) を実行します。来歴解析、blob キー復号、否定文中の列挙対象・経路の順序、API エラー、検索取得数、Azure 呼び出しの記録（再試行・トークンキャッシュ）、図の定義とコード・ルートの整合を検証します。Bicep との照合はリポジトリ上で `python -m unittest src.tests.test_architecture -v` を実行したときだけ行われます（`infra/` はイメージに含めないため）。
ナレッジ構築スクリプトは `python -m unittest discover -s scripts\tests -v` で検証できます。同期待機、トークン期限、代替投入の既定無効・権限条件・失敗時の後片付け・転送データの整合性を対象とする18件が成功しています。モックを使うテストは Azure 上の権限反映や実際の Blob 投入を保証しません。

## ローカルで実行

デプロイ済みの azd 環境と、その Azure リソースにアクセスできる Azure CLI のサインインが必要です。次はリポジトリのルートから PowerShell で実行します。

```powershell
python -m pip install -r src\requirements.txt
az login
azd env select kgdemo
$values = azd env get-values --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw "azd 環境の読み込みに失敗しました。" }
foreach ($name in @('SEARCH_ENDPOINT', 'OPENAI_ENDPOINT', 'FOUNDRY_ENDPOINT')) {
    if (-not $values.$name) { throw "azd 環境に $name がありません。" }
}
foreach ($name in @('SEARCH_ENDPOINT', 'OPENAI_ENDPOINT', 'FOUNDRY_ENDPOINT',
    'CHAT_DEPLOYMENT', 'CHAT_MODEL', 'EMBEDDING_DEPLOYMENT', 'DECISION_DEPLOYMENT',
    'IQ_MODEL', 'KNOWLEDGE_SOURCE_NAME', 'KNOWLEDGE_BASE_NAME', 'GRAPH_NAME')) {
    if ($values.$name) { [Environment]::SetEnvironmentVariable($name, $values.$name, 'Process') }
}
[Environment]::SetEnvironmentVariable('ALLOWED_EMAIL_DOMAIN', '', 'Process')
Set-Location src
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

ブラウザーで `http://127.0.0.1:8000/` を開きます。接続先を渡さず起動すると検索時に `UnsupportedProtocol` が発生します。ローカルでは Container Apps の組み込み認証がないためドメイン制限を無効にし、外部からアクセスできないループバックアドレスに限定しています。検索やモデルの呼び出しには Azure の利用料金が発生します。

## Azure へのデプロイ

### 必要なもの

- Python 3.12、Azure CLI、Azure Developer CLI (`azd`)。ローカル Docker は不要（ACR リモートビルド）。
- 対象サブスクリプションへのリソース作成・RBACロール割り当て・予算作成権限。
- Foundry IQ entity graph プレビューと Search Serverless、上記モデルの利用権限・クォータ。これらを利用できないサブスクリプションでは動作しません。
- Japan East で検証。モデルやプレビュー機能の提供条件は変更されます。

**導入時の制約:** 稼働中デモとコードの `azd deploy` は確認済みですが、NSP によるローカル Blob 接続の403が残っています。新規環境の `azd up` 完走は未検証です。後述の代替投入経路も実環境での一括検証が未完了のため、既定では無効です。

```powershell
az login --use-device-code
azd auth login --use-device-code
azd env new kgdemo --location japaneast
azd env set AZURE_SUBSCRIPTION_ID "<subscription-id>"
azd up
```

既存の `kgdemo` 環境を使う場合は `azd env select kgdemo`。既にデプロイ済みのため、コードだけの変更には `azd deploy` を使用できます。`azd provision` は azd 環境の `SERVICE_WEB_IMAGE_NAME`（デプロイ済みイメージ）を引き継ぐため、再プロビジョニングで画面が Azure の初期画面に戻ることはありません。

処理内容:

1. `preprovision`: 現在の外向き IP を取得し、画面の CIDR 許可リストを設定。
2. Bicep: Search Serverless、Foundry、4モデル、Blob、NSP、ACR Basic、Container Apps、月額警告予算と RBAC を作成。
3. `postprovision`: 原本をアップロードし、オントロジー付き Knowledge Source を構築。同期後に Knowledge Base を作成。
4. ACR で依存パッケージのインストールと回帰テスト。成功したコンテナをデプロイ。

### アクセス制御

**Entra 認証（推奨）:** `AUTH_CLIENT_ID` を設定すると、Container Apps の組み込み認証が有効になり、IP 制限は外れます。

- 未サインインのブラウザーは Entra のサインイン画面へリダイレクトされます。`/health` だけは認証の対象外です。
- アプリ側でも、認証ヘッダーのメールアドレスまたは UPN が `@<ALLOWED_EMAIL_DOMAIN>` で終わるかを検証します。それ以外は 401 または 403 を返します。
- クライアントが送った `X-MS-CLIENT-PRINCIPAL*` ヘッダーは、組み込み認証が除去し、検証済みの値に置き換えます。アプリ側の検証は、この前提の上での多層防御です。組み込み認証を無効にしたまま `ALLOWED_EMAIL_DOMAIN` だけで保護しないでください。

アプリ登録はリダイレクト URI に `https://<fqdn>/.auth/login/aad/callback` を指定し、ID トークンの発行を有効にします。クライアント シークレットは不要です。

```powershell
azd env set AUTH_CLIENT_ID "<app-registration-client-id>"
azd env set AUTH_TENANT_ID "<tenant-id>"   # 空ならデプロイ先テナント
azd env set ALLOWED_EMAIL_DOMAIN "microsoft.com"
azd provision
```

サインインできるのは、`AUTH_TENANT_ID` のテナントに存在するユーザーだけです。メンバーとゲストのどちらでも構いません。

- `AADSTS700016` が発生した場合は、`AUTH_CLIENT_ID` と認証先の `AUTH_TENANT_ID` を確認してください。シングルテナントのアプリ登録では、その登録先テナントを指定する必要があります。修正後は `azd provision` で認証設定を反映します。
- Microsoft 社員全員を対象にする場合は、Microsoft 本社テナント（`72f988bf-86f1-41af-91ab-2d7cd011db47`）にアプリを登録します。登録には Service Tree ID（`serviceManagementReference`）が必要です。
- FDPO などの検証用テナントでは、マルチテナントのアプリ登録がポリシーで禁止されている場合があります。その場合、サインインできるのはそのテナントにアカウントを持つユーザーだけです。

**IP 制限:** `AUTH_CLIENT_ID` が空の場合、デモ画面は明示した CIDR だけを許可します。

- 複数の CIDR はカンマで区切ります。
- `0.0.0.0/0` や `::/0` は許可しません。
- 端末、VPN、回線が変わった場合は、設定を更新して `azd provision` を実行してください。
- `DEMO_ALLOWED_CIDR` は NSP のアップロード元の許可にも使うため、認証を使う場合も設定が必要です。

```powershell
azd env set DEMO_ALLOWED_CIDR "<presenter-public-ip>/32"
azd provision
azd deploy
```

### ネットワークと原本の更新

このサブスクリプションの組織ポリシーに合わせ、Blob は `SecuredByPerimeter`、NSP は Enforced。同一サブスクリプションのマネージドIDと指定したアップロード元 CIDR を許可しています。共有キー認証は使用しません。

NSP の判定に使われる送信元は接続経路に依存します。再アップロード時に403 `AuthorizationFailure` になる場合は、Azure 側の NSP 診断と実際の送信元を確認してください。単純な待ち時間延長では解決しない場合があります。境界を全公開する回避策は採用していません。

同一サブスクリプションの Container Apps のマネージド ID を使う [代替投入スクリプト](scripts/upload_via_container.py) を用意しています。ローカルの PUT が403 `AuthorizationFailure` を返し、かつ `ALLOW_CONTAINER_UPLOAD=true` を明示した場合に限り使用します。他の認証・転送エラーを代替経路で隠しません。**実環境での一括検証が未完了のため、既定では実行せず明示的なエラーで停止します。**

- NSP は Enforced のままです。アプリ ID に期限45分の一時ロールを割り当てます。権限は Blob の read / write のみで、両方に原本名と有効期限の条件を適用します。削除・管理操作は付与しません。
- Container Apps のコンソールを1接続で使用し、チャンクごとの完了を待って転送します。Blob の PUT にはローカル原本の `Content-MD5` を付け、転送不一致をサーバー側で拒否させます。認証トークンはコンソールへ転送せず、コンテナー内で取得し、コマンド引数やログへ出しません。
- 権限反映は最大20分待ちます。終了時は、この実行で作った固有 ID の割り当て・ロールだけを削除して404を確認します。削除確認に失敗した場合は成功扱いせず、対象 ID を表示します。強制終了で後片付けできない場合も、データアクセスは期限条件で失効しますが、ロール定義・割り当て自体は管理者による削除が必要です。
- 実行者にはカスタムロール・条件付き割り当ての作成と削除、および Container Apps コンソールへのアクセス権限も必要です。新しい Bicep 出力 `WEB_RESOURCE_ID` / `WEB_IDENTITY_PRINCIPAL_ID` が必要で、古い環境設定のままでは使用できません。
- scale-to-zero のアプリを、認証の対象外の `/health` へ HTTP でアクセスして起動してから接続します。IP 制限を使う環境では、実行端末の IP が `DEMO_ALLOWED_CIDR` に含まれないと 403 で停止します。その場合は許可リストを更新して `azd provision` を実行してください。

専用 Blob による期限前の操作成功・期限後の拒否と、現在のアプリコンテナーへの15原本の転送（SHA-256一致）は確認済みです。コンテナー内アップローダーの Python 版と curl 版（Python なし環境）は、模擬 ID エンドポイントでのトークン取得と Azure Blob への PUT 到達（模擬トークンのため401）を確認済みです。一方、この自動化による15 Blob の実投入、初期イメージでの実投入、新規 `azd up` 全体、障害時の実環境での後片付けは未検証です。これらの確認前に代替経路を既定で有効にしないでください。

**現在のデプロイ環境は、再アップロードの403を避けるため `SKIP_CORPUS_UPLOAD=true` で、正常に取り込み済みの変更のない15原本を再利用しています。** コーパスは変更していません。これはネットワーク問題自体の修復ではありません。新規環境の既定値は false で、初回アップロードは省略できません。

```powershell
# 取り込み済み原本に変更がなく、KB 設定だけを更新する場合
python scripts\setup_knowledge.py --skip-upload

# 原本やオントロジーを変更する場合: Blob への投入経路を検証・確保してから実行
azd env set SKIP_CORPUS_UPLOAD false
python scripts\setup_knowledge.py --recreate
```

`--recreate` は既存の Knowledge Base / Knowledge Source を削除して再構築します。再構築中は検索できません。オントロジーの変更は通常の更新では反映されません。
既存の Knowledge Source に原本をアップロードした場合は、インデクサーを新たに実行し、その実行の完了を待ちます。差分同期では処理件数が0になる場合もあり、ステータスの成功だけでは各文書の反映を保証できません。変更した文書を検索・引用で確認してください。同期エラー時の再試行・リセットでは再抽出費用が発生する場合があります。

### 費用: 月10,000円以内を目指す低頻度デモ運用

2026-12-08 の Azure Retail Prices API（Japan East / JPY）を確認した概算です。税・契約割引・為替・価格改定は別です。**利用量に応じた従量課金であり、月額上限を保証する構成ではありません。**

| 項目 | 確認した単価・前提 |
|---|---|
| ACR Basic | 約26.51円/日 ≒ 795円/30日。容量超過・ビルドは別 |
| Search Serverless | 約46.06円/CU時間、約45.98円/GB月。固定 Search Unit は配置しない |
| gpt-6.2-sol / DataZoneStandard / 短い文脈 | 入力約381.83円、出力約1,909.14円 / 各100万トークン |
| gpt-6.1-sol / GlobalStandard / 短い文脈 | 入力約318.19円、出力約1,590.95円 / 各100万トークン |
| Decision 1.1 / Global | 約6.68円 / 100万トークン |
| Container Apps | 最小0・最大2レプリカ、各0.5 vCPU / 1 GiB。処理中は課金 |
| Blob・Log Analytics・転送・埋め込み | 小容量を想定。別途従量課金 |

例えば月50回程度の両方式比較、計画を含む GPT 合計入力500万・出力50万トークン以内、Search 10 CU時間以内、インデックス0.1GB程度なら、余裕を含めて **約3,000～6,000円/月が目安**。初回抽出・再抽出・反復評価は別枠で余裕を確保し、実請求を確認してください。1画面の「全問評価」は10回の両方式比較、CLIの3試行は30回です。

リソースグループ単位で **50 USD/月の警告予算**を作成済み（実請求通貨はUSDと確認）。約159円/USDの換算なら約7,950円です。実績80%と予測100%で Owner に通知する設定です。請求通貨がJPYの環境では `azd env set BUDGET_AMOUNT 10000` に変更できます。

**予算は警告のみで自動停止しません。** 通知の宛先・受信、実請求、為替、利用回数を Azure Cost Management で確認してください。不要になったら、削除対象がこのデモ環境であることを確認して `azd down` で削除します。

## 主なファイル

- [原本](data/corpus/) / [オントロジー](data/ontology.json) / [正解](data/eval/ground_truth.json)
- [FastAPI](src/app/main.py) / [UI](src/app/static/) / [アーキテクチャ定義](data/architecture.json) / [取り込みスナップショット](data/ingestion/snapshot.json)
- [Bicep](infra/) / [azd 定義](azure.yaml)
- [ナレッジ構築](scripts/setup_knowledge.py) / [代替投入](scripts/upload_via_container.py) / [反復評価](scripts/run_eval.py) / [取り込みスナップショット取得](scripts/export_ingestion_snapshot.py)

## 一次資料・参考実装

- [Foundry IQ entity graph](https://learn.microsoft.com/azure/search/agentic-knowledge-source-how-to-entity-graph)
- [Foundry IQ 紹介](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/foundry-iq-introducing-knowledge-graphs-engineered-for-agents/4572683)
- [Microsoft Foundry のデモ](https://github.com/microsoft-foundry/ignite-2026-demos/tree/main/foundry-iq)
- [Foundry IQ demo](https://github.com/farzad528/foundry-iq-demo)
- [Foundry IQ graph lab](https://github.com/nohanaga/foundry-iq-graph-lab)
- [Foundry IQ の費用管理](https://learn.microsoft.com/azure/search/search-sku-manage-costs)
- [Search 料金](https://azure.microsoft.com/pricing/details/search/) / [モデル料金](https://azure.microsoft.com/pricing/details/azure-openai/)
- [Azure Retail Prices API](https://prices.azure.com/api/retail/prices)

本デモは entity graph を使用します。topic graph のコミュニティ要約・階層的トピック探索は実装していません。
