# DaVinci Resolve integration (Resolve 21.2)

The integration is a thin Fusion Comp script.  It does not copy or reimplement
the PSD parser/compiler.

## Flow (one-click)
1. Empty Comp guard: only a Composition with 0 tools or only unconnected
   MediaOut tool(s) is accepted.  Anything else is refused without conversion
   or paste (no modification).
2. File picker selects a `.psd`.
3. Output path is `<PSD folder>\<PSD stem>_fusion`.
4. Bridge (`psd2fusion_bridge.py --request`) runs convert_arranged -> relink ->
   arrange_file, writing a UTF-8 result file with `status=`/`output=`/
   `arranged_comp=`/`nodes=` (4 lines).
5. `bmd.readfile(arranged_comp)` + `Paste` into current Comp, with verification:
   identity unchanged, tool count == before + expected_nodes, existing tools
   preserved, added MediaOut connected, FlowView positions readable.
6. On failure, undo rollback + verification.

## Install
`pwsh -NoProfile -File .\scripts\install_resolve.ps1` (Resolve 21.2 README.md
supported; venv Python prioritized). Idempotent; `-Uninstall` removes.

## Slice 2 実機検証 (2026-12-31, Resolve Studio 21.2.1.7)
- 環境/WorkBoard: `shiro-ws` → `resolve` を正式順序で取得（orca-window-lead / task_psd2fusion-slice2）→ 解放済み。プロジェクト `PSD2Fusion-OneClick-QA-20261231`、Agent-Testフォルダ配下、タイムライン3本、保存済み。制作プロジェクトPYCDには触れていない。
- 新規FusionCompは未接続MediaOut1を1個既に持つ（ツール0個ではない）。空Compガード（未接続MediaOutのみ許可）がこれを許可し、変換・Pasteに成功。
- 非空Comp拒否: 初回成功後の同一comp（25ツール）で再度メニュー実行→ファイル選択前に拒否。文言: `The current Fusion Composition is not empty (25 tool(s)). Create a new or empty Fusion Composition and run this script again. No conversion or insertion was performed.`。出力フォルダmtime・内容不変、ツール構成不変。
- reused: 別タイムライン`PSD2Fusion-OneClick-QA-Reuse`の新規FusionComp（未接続MediaOut1のみ）で同じPSDを実行→成功（同一出力パス・Nodes:24・inserted 24 tools）。ExportFusionComp確認: ツール数25、MediaOut1_1接続、Loader 4個実在、座標オフセット初回と同一。
- 日本語＋空白パス: `...\日本語 フォルダ\テスト カット.psd`で成功。出力先 `...\日本語 フォルダ\テスト カット_fusion\テスト カット-5b40dc5cd3\`。ツール数25、MediaOut1_1接続、Loader 4個実在、オフセット同一。
- Paste座標: 整列compのViewInfo.PosとPaste後compのViewInfo.Posを比較。Pasteは相対レイアウトを保持するが、全24ツール（MediaOut1_1含む）に一定オフセット (-891.0, +501.93)（comp座標単位）を加える。24/24で同一オフセット、相対配置完全一致。オフセットは初回・再利用・日本語パスで同一（決定的）。注: Slice 3実測では絶対オフセットが実行間で変動した（CLI-OK (-1243.0,+152.13)、CLI-Reuse (-891.0,+501.93)、CLI-JA (-891.0,+501.93)、Menu-OK (-1243.0,+152.13)、CLI-AfterDel (-528.0,+218.13)）。Paste時のFusionビュー状態等に依存して絶対オフセットが変わる可能性がある。相対整列は常に保持。FlowView:GetPosはcomp座標と `GetPos=(comp_x/110, comp_y/33)+view offset` の関係（例 LoaderR_Base after (-236.5,-120.45) → GetPos(-2.649,-4.14)、view offset ≈(-0.499,-0.49)）。相対整列は実現済み、絶対座標を整列compと一致させるかは今後の判断事項。
- Loader 4個（LoaderR_Base / LoaderR_Clipped / PSD_PixelMaskR_Base / PSD_PixelMaskR_Clipped）の参照PNGは出力assets配下に実在。
- 既存資産非破壊: Converted-Cutsの4カットとREADME-JA.md、transfer-index.json、arrange_layout.py、nodekit_semantic.pyのmtimeは検証前（2026/12/30）から不変。制作プロジェクトPYCD未操作。
- 証跡: `E:\CodexCache\Temp\psd2fusion-oneclick-slice2\`（REPORT.md、evidence\*.png/*.json/*.comp、解析スクリプト）。
- コード変更: なし（バグ未発見）。

## Slice 3: silent success / automation

### 実装仕様
- Menu run: success is silent (console log only); failures/refusals show dialog.
- Automation data keys on target comp: `PSD2Fusion.AutomationSource` (PSD path), `PSD2Fusion.AutomationStatusFile` (JSON output path).
- Status JSON fields: status (ok/error/refused), phase, source, output, arranged_comp, nodes, detail, message, plus tool_count_after/mediaout_connected when available.
- GUI-free CLI: `venv\Scripts\python.exe repo\scripts\resolve\psd2fusion_resolve.py <psd> [--timeline NAME] [--item-index N] [--status-file PATH] [--timeout SEC] [--lua PATH]`.

### 実機検証結果 (2026-12-31, Resolve Studio 21.2.1.7)
- 環境/WorkBoard: `shiro-ws` → `resolve` を正式順序で取得（orca-window-lead / task_psd2fusion-slice3-qa）→ 解放済み。プロジェクト `PSD2Fusion-Slice3-QA-20261231`、Agent-Testフォルダ配下、タイムライン7本、保存済み。制作プロジェクトPYCD未操作。
- メニュー成功時サイレント: タイムライン `Slice3-Menu-OK` でメニュー実行→`menu-test.psd` 選択→変換・Paste成功。ダイアログ一切なし（cua-driverポーリング18秒、Resolve PID 25100メインウィンドウのみ）。出力 `menu-test_fusion` 生成、コンポジション25ツール。
- メニュー失敗時ダイアログ: タイムライン `Slice3-Menu-Bad` で `bad.psd` 選択→0.8秒でウィンドウ `PSD2Fusion failed`。本文: `PSD2Fusion failed.` / `phase: converter_failed` / `input PSD: ...\bad.psd` / `output directory: ...\bad_fusion` / `bridge exit code: 2` / `stderr: PSD2FUSION_PHASE=converter_start ... ValueError: 28531 is not a valid ColorMode` / `artifact exists: no` / `current comp resolved: yes (composition)`。OKクリック後Comp 1ツールまま、`bad_fusion` 未生成。
- メニュー非空Comp拒否ダイアログ: `Slice3-Menu-OK`（25ツール）でメニュー再実行→ファイル選択前に拒否。文言: `The current Fusion Composition is not empty (25 tool(s)).\nCreate a new or empty Fusion Composition and run this script again.\nNo conversion or insertion was performed.`
- CLI成功（初回）: タイムライン `Slice3-CLI-OK`、Editページから。exit 0, status=ok, phase=success, nodes=24, tool_count_after=25, mediaout_connected=true, fusion_page_opened=true, timecode=01:00:00:00。ウィンドウ・ダイアログ一切増えず。証跡: `cli1-stdout.json`, `cli1-status.json`。
  - 注: 修正途中の初回実行ではFusionページ非アクティブで `Fusion Paste returned false` 失敗（phase=graph_insertion）。対策としてCLIに「対象タイムラインcurrent化→対象アイテム先頭へSetCurrentTimecode→`resolve.OpenPage("fusion")`→`fusion.GetCurrentComp()`と対象アイテムcompの同一性を一時トークンで確認」を実装し、以降非Fusionページからでも成功。
- CLI再利用（reused）: タイムライン `Slice3-CLI-Reuse`（Editページ）→ exit 0, status=ok, nodes=24, tool_count_after=25, mediaout_connected=true, fusion_page_opened=true。既存 `masked-clipping_fusion` 再利用。
- CLI失敗（不正PSD）: タイムライン `Slice3-CLI-Bad`（Editページ）→ `bad.psd` → exit 1, status=error, phase=converter_failed, output=`...\bad_fusion`, arranged_comp="", nodes=null。ダイアログなし、Comp 1ツールまま、`bad_fusion` 未生成。
- CLI拒否（非空Comp）: `Slice3-CLI-OK`（25ツール、Editページ）→ exit 1, status=refused, phase=empty_comp_guard, detail=`Composition not empty (25 tools).`。出力フォルダmtime不変、ダイアログなし、ツール数25のまま。
- CLI日本語＋空白パス: タイムライン `Slice3-CLI-JA`（Editページ）→ `日本語 フォルダ\テスト カット.psd` → exit 0, status=ok, output=`...\日本語 フォルダ\テスト カット_fusion\テスト カット-5b40dc5cd3`, nodes=24, tool_count_after=25, mediaout_connected=true。
- 旧9月版廃棄と `--timeline` 指定: 旧9月版 `D:\Documents\PSD2Fusion` を削除（8520ファイル、1,128,822,344バイト、削除後不在確認、アクティブな参照なし）。現在タイムラインを `Slice3-Menu-OK`（Editページ）にしたまま `--timeline Slice3-CLI-AfterDel` 指定でCLI実行 → exit 0, status=ok, timeline=`Slice3-CLI-AfterDel`, tool_count_after=25, mediaout_connected=true, fusion_page_opened=true。CLIが対象タイムラインへ切替え、Fusionページを開いてPasteできることを確認。

### CLIの前提
- Fusionページを自動で開く（対象タイムラインcurrent化→対象アイテム先頭へSetCurrentTimecode→`resolve.OpenPage("fusion")`）。
- 対象compの同一性を一時トークンで確認（`fusion.GetCurrentComp()` と対象アイテムcomp）。
- 失敗時はダイアログなしでstatus JSONを出力。exit 1 = statusがerror/refused（変換失敗・空Comp拒否等）、exit 2 = CLI内部エラー（Resolve接続不可、対象comp不在、同一性確認失敗、タイムアウト等）。
- `--timeline NAME` で対象タイムラインを指定可能（現在のタイムラインとは別でも切替えて実行）。

### 既知の制約
- PasteはFusionページのアクティブcompが必要（CLIが自動化）。
- 自動モードは失敗時もダイアログなしでstatus JSON＋exit code。
- 絶対座標オフセットは実行間で変動する可能性あり（相対整列は常に保持）。Slice 3実測: CLI-OK (-1243.0,+152.13)、CLI-Reuse (-891.0,+501.93)、CLI-JA (-891.0,+501.93)、Menu-OK (-1243.0,+152.13)、CLI-AfterDel (-528.0,+218.13)。Slice 2の3回はすべて (-891.0,+501.93)。
- 複数クリップを持つタイムラインでのアイテム選択は未検証（`--item-index`）。
- Resolve 21.2.1.7以外のバージョンは未検証。

### 全コンポジション検証
成功5本（CLI-OK / CLI-Reuse / CLI-JA / Menu-OK / CLI-AfterDel）: ツール25、MediaOut1_1が `MergeR_Base_b610a03b25` に接続、元のMediaOut1は未接続のまま保持、Loader 4個の参照PNGがすべて出力assets配下に実在。追加23ツールの座標差は一定オフセットで相対レイアウト完全保持。失敗/拒否comp（CLI-Bad / Menu-Bad）: 1ツール（元の未接続MediaOut1のみ）のまま不変。既存資産非破壊: Converted-Cuts 4カット・transfer-index.json・arrange_layout.py・nodekit_semantic.py 不変、PYCD未操作。

証跡: `E:\CodexCache\Temp\psd2fusion-oneclick-slice3\`（REPORT.md、evidence\*.json/*.comp、analyze_all.py）。
コード変更: なし（バグ未発見）。

### 将来の改善候補（2026-12-31 オーナー判断で今回対象外・記録のみ）
- Paste後の絶対座標補正（整列compの座標と完全一致させる。現状は相対整列のみ保持）。
- 複数クリップを持つタイムラインでの `--item-index` によるアイテム選択の実機検証・対応。

### クローズ
2026-12-31、Slice 3完了をもってPSD2Fusionワンクリック化はクローズ（オーナー判断）。
